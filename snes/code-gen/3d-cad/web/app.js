/**
 * Main interactive controller for SNES SuperFX AI 3D Mesh Coder.
 *
 * Loads ml/out/mesh3d_llm.bin directly and drives:
 *   - 6-subject selector (STARFIGHTER, MECH, TOWER, SATELLITE, CRYSTAL, ROCKET)
 *   - Authentic 256x224 SNES Mode 3 + Beveled SuperFX HUD (VERT/TRI/VIS, FPS gauge, bytecode)
 *   - Real-time drag/touch 3D orbit + wheel zoom + D-pad/ABXY gamepad + keyboard controls
 *   - Live 3D CSG Bytecode Step Scrubber assembling the 3D mesh primitive-by-primitive
 *   - 6x16-shade Lambertian Material Palette inspector
 *   - [ Visual Pipeline | Inside the Assembly ] explainer & assembly walkthrough
 */

import {
  CANVAS_W,
  CANVAS_H,
  DEFAULT_YAW,
  DEFAULT_PITCH,
  DEFAULT_CAM_DIST,
  MIN_CAM_DIST,
  MAX_CAM_DIST,
  PROMPT_META,
  PROMPT_HUD_NAMES,
  OP_NAMES,
  OP_HUD_NAMES,
  opCategory,
  bgr555ToHex,
  unpackModel,
  createLlmSession,
  stepLlmSession,
  compileMesh,
  renderMesh,
  blitFbToImageData,
} from "./mesh3d_engine.js";
import { createMesh3dExplainer } from "./explainer.js";
import { createMesh3dCodeTour } from "./code_tour.js";

// =============================================================================
// Crisp 5x7 Pixel Bitmap Font for Authentic SNES BG2 HUD
// =============================================================================

const FONT_5X7 = {
  " ": [0, 0, 0, 0, 0, 0, 0],
  "0": [0x0e, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0e],
  "1": [0x04, 0x0c, 0x04, 0x04, 0x04, 0x04, 0x0e],
  "2": [0x0e, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1f],
  "3": [0x1f, 0x02, 0x04, 0x06, 0x01, 0x11, 0x0e],
  "4": [0x02, 0x06, 0x0a, 0x12, 0x1f, 0x02, 0x02],
  "5": [0x1f, 0x10, 0x1e, 0x01, 0x01, 0x11, 0x0e],
  "6": [0x06, 0x08, 0x10, 0x1e, 0x11, 0x11, 0x0e],
  "7": [0x1f, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
  "8": [0x0e, 0x11, 0x11, 0x0e, 0x11, 0x11, 0x0e],
  "9": [0x0e, 0x11, 0x11, 0x0f, 0x01, 0x02, 0x0c],
  A: [0x0e, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11],
  B: [0x1e, 0x11, 0x11, 0x1e, 0x11, 0x11, 0x1e],
  C: [0x0e, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0e],
  D: [0x1c, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1c],
  E: [0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x1f],
  F: [0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x10],
  G: [0x0e, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0f],
  H: [0x11, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11],
  I: [0x0e, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0e],
  J: [0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0c],
  K: [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
  L: [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1f],
  M: [0x11, 0x1b, 0x15, 0x15, 0x11, 0x11, 0x11],
  N: [0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11],
  O: [0x0e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e],
  P: [0x1e, 0x11, 0x11, 0x1e, 0x10, 0x10, 0x10],
  Q: [0x0e, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0d],
  R: [0x1e, 0x11, 0x11, 0x1e, 0x14, 0x12, 0x11],
  S: [0x0f, 0x10, 0x10, 0x0e, 0x01, 0x01, 0x1e],
  T: [0x1f, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
  U: [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e],
  V: [0x11, 0x11, 0x11, 0x11, 0x11, 0x0a, 0x04],
  W: [0x11, 0x11, 0x11, 0x15, 0x15, 0x1b, 0x11],
  X: [0x11, 0x11, 0x0a, 0x04, 0x0a, 0x11, 0x11],
  Y: [0x11, 0x11, 0x0a, 0x04, 0x04, 0x04, 0x04],
  Z: [0x1f, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1f],
  ":": [0x00, 0x04, 0x04, 0x00, 0x04, 0x04, 0x00],
  ".": [0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x04],
  "-": [0x00, 0x00, 0x00, 0x1f, 0x00, 0x00, 0x00],
  "+": [0x00, 0x04, 0x04, 0x1f, 0x04, 0x04, 0x00],
  "/": [0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10],
  "[": [0x0e, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0e],
  "]": [0x0e, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0e],
  "(": [0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02],
  ")": [0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08],
  "#": [0x0a, 0x1f, 0x0a, 0x0a, 0x1f, 0x0a, 0x00],
  ">": [0x10, 0x18, 0x1c, 0x1e, 0x1c, 0x18, 0x10],
};

function drawPixelText(ctx, text, x, y, color, spacing = 6) {
  ctx.fillStyle = color;
  let cx = x;
  const s = String(text).toUpperCase();
  for (let i = 0; i < s.length; i++) {
    const glyph = FONT_5X7[s[i]] || FONT_5X7[" "];
    for (let row = 0; row < 7; row++) {
      const bits = glyph[row];
      if (!bits) continue;
      for (let col = 0; col < 5; col++) {
        if (bits & (16 >> col)) {
          ctx.fillRect(cx + col, y + row, 1, 1);
        }
      }
    }
    cx += spacing;
  }
}

function pad3(n) {
  return String(Math.max(0, Math.min(999, Math.round(n)))).padStart(3, "0");
}

function opHudColor(op) {
  if (op <= 6) return "#38e8ff";      // Primitives: cyan
  if (op >= 45 && op <= 50) return "#4ade80"; // Materials: emerald
  if (op >= 34 && op <= 44) return "#facc15"; // Mirror/Rot/Loop/Stack/Home: gold
  if (op === 51) return "#fb7185";    // HALT: coral
  return "#eef2ff";                   // Move / Scale: crisp white
}

// =============================================================================
// Application State
// =============================================================================

const state = {
  model: null,
  promptId: 0,
  seed: 1,
  yawFloat: DEFAULT_YAW,
  pitchFloat: DEFAULT_PITCH,
  camDist: DEFAULT_CAM_DIST,
  wireframe: false,
  autoOrbit: true,
  paceReal: true,
  viewHud: true,
  crtOn: false,

  // Engine A streaming session
  llmSession: null,
  llmGenerating: false,
  llmAccumMs: 0,
  llmTokenIntervalMs: 65, // ~2.5s lively pace for real-time code streaming

  // Compiled mesh & step scrubber
  prog: [],
  fullMesh: null,
  activeMesh: null,
  scrubStep: 0,
  scrubPlaying: false,
  scrubAccumMs: 0,
  scrubIntervalMs: 110,

  // Render telemetry
  visibleTris: 0,
  pixelsDrawn: 0,
  estFps: 16.0,

  // Held D-pad directions
  held: { up: false, down: false, left: false, right: false },

  // Pointer drag state
  dragging: false,
  dragLastX: 0,
  dragLastY: 0,
};

// Offscreen 160x128 Mode 3 canvas for blitting into HUD
const offCanvas = document.createElement("canvas");
offCanvas.width = CANVAS_W;
offCanvas.height = CANVAS_H;
const offCtx = offCanvas.getContext("2d");
const offImg = offCtx.createImageData(CANVAS_W, CANVAS_H);
const fbBuf = new Uint8Array(CANVAS_W * CANVAS_H);

let els = {};
let explainerCtrl = null;
let codeTourCtrl = null;

// =============================================================================
// Hardware-Authentic 256x224 SNES Mode 3 + Beveled SuperFX HUD Renderer
// =============================================================================

function drawHudFrame(ctx) {
  const W = 256;
  const H = 224;

  // Recessed studio panel background
  ctx.fillStyle = "#0b0f1d";
  ctx.fillRect(0, 0, W, H);

  // Subtle top bar strip
  ctx.fillStyle = "#13192d";
  ctx.fillRect(0, 0, W, 12);
  ctx.fillStyle = "#263252";
  ctx.fillRect(0, 12, W, 1);

  // Tiny Arwing icon (left) & star icon (right)
  ctx.fillStyle = "#38e8ff";
  ctx.fillRect(7, 3, 2, 2);
  ctx.fillStyle = "#e2e8f0";
  ctx.fillRect(5, 5, 6, 3);
  ctx.fillStyle = "#ef4444";
  ctx.fillRect(4, 7, 2, 2);
  ctx.fillRect(10, 7, 2, 2);

  // Top title: SUPER FX2 // AI 3D CODER
  drawPixelText(ctx, "SUPER FX2", 26, 3, "#facc15", 6);
  drawPixelText(ctx, "//", 86, 3, "#38e8ff", 6);
  drawPixelText(ctx, "AI 3D CODER", 104, 3, "#f1f5f9", 6);

  ctx.fillStyle = "#facc15";
  ctx.fillRect(243, 5, 3, 1);
  ctx.fillRect(244, 4, 1, 3);

  // Row 2 status bar: (PROMPT)  #SEED  [SOL/WIR]  SPIN/HOLD/GEN.
  const pHud = PROMPT_HUD_NAMES[state.promptId].trim();
  // Gold prompt pill frame
  ctx.fillStyle = "#182038";
  ctx.fillRect(10, 16, 62, 11);
  ctx.strokeStyle = "#d99a26";
  ctx.lineWidth = 1;
  ctx.strokeRect(10.5, 16.5, 61, 10);
  const pxOff = 13 + Math.floor((56 - pHud.length * 6) / 2);
  drawPixelText(ctx, pHud, pxOff, 18, "#facc15", 6);

  drawPixelText(ctx, "#" + pad3(state.seed), 88, 18, "#cbd5e1", 6);

  if (state.wireframe) {
    drawPixelText(ctx, "[WIR]", 134, 18, "#38e8ff", 6);
  } else {
    drawPixelText(ctx, "[SOL]", 134, 18, "#4ade80", 6);
  }

  const modeTag = state.llmGenerating
    ? "GEN."
    : state.scrubPlaying
      ? "BLD."
      : state.autoOrbit
        ? "SPIN"
        : "HOLD";
  drawPixelText(ctx, modeTag, 198, 18, state.llmGenerating ? "#38e8ff" : "#facc15", 6);

  // Left Telemetry Rail (VERT / TRI / VIS)
  const nVerts = state.activeMesh ? state.activeMesh.nVerts : 0;
  const nTris = state.activeMesh ? state.activeMesh.nTris : 0;
  const visTris = state.llmGenerating ? 0 : state.visibleTris;

  ctx.fillStyle = "#2b3759";
  ctx.fillRect(5, 34, 6, 1);
  ctx.fillRect(5, 34, 1, 6);
  ctx.fillRect(5, 159, 6, 1);
  ctx.fillRect(5, 154, 1, 6);

  drawPixelText(ctx, "VERT", 8, 52, "#7c8db5", 6);
  drawPixelText(ctx, pad3(nVerts), 10, 62, "#f8fafc", 6);

  drawPixelText(ctx, "TRI", 10, 86, "#38e8ff", 6);
  drawPixelText(ctx, pad3(nTris), 10, 96, "#f8fafc", 6);

  drawPixelText(ctx, "VIS", 10, 120, "#4ade80", 6);
  drawPixelText(ctx, pad3(visTris), 10, 130, "#f8fafc", 6);

  // Right Telemetry Rail (FPS + Vertical Emerald Gauge)
  ctx.fillStyle = "#2b3759";
  ctx.fillRect(245, 34, 6, 1);
  ctx.fillRect(250, 34, 1, 6);
  ctx.fillRect(245, 159, 6, 1);
  ctx.fillRect(250, 154, 1, 6);

  drawPixelText(ctx, "FPS", 220, 52, "#4ade80", 6);
  const fpsStr = state.llmGenerating ? "--.-" : state.estFps.toFixed(1);
  drawPixelText(ctx, fpsStr, 217, 62, "#f8fafc", 6);

  // Vertical 10-bar emerald gauge (x=229, y=80..140)
  ctx.fillStyle = "#161f36";
  ctx.fillRect(227, 78, 10, 64);
  ctx.strokeStyle = "#3c4d73";
  ctx.strokeRect(227.5, 78.5, 9, 63);

  let litBars = 0;
  if (state.llmGenerating) {
    litBars = Math.min(10, Math.round((state.prog.length / 44) * 10));
  } else {
    litBars = Math.max(1, Math.min(10, Math.round((state.estFps / 20.0) * 10)));
  }
  for (let i = 0; i < 10; i++) {
    const by = 135 - i * 6;
    const isLit = i < litBars;
    if (isLit) {
      ctx.fillStyle = state.llmGenerating ? "#38e8ff" : i >= 7 ? "#34d399" : "#22c55e";
    } else {
      ctx.fillStyle = "#1f2944";
    }
    ctx.fillRect(229, by, 6, 4);
  }

  // Centered 160x128 3D Viewport Bevel (x=48..207, y=32..159)
  ctx.fillStyle = "#3b4c74";
  ctx.fillRect(46, 30, 164, 132);
  ctx.fillStyle = "#1b243d";
  ctx.fillRect(47, 31, 162, 130);

  // Gold corner accents on bezel
  ctx.fillStyle = "#facc15";
  ctx.fillRect(46, 30, 5, 2);
  ctx.fillRect(46, 30, 2, 5);
  ctx.fillRect(205, 30, 5, 2);
  ctx.fillRect(208, 30, 2, 5);
  ctx.fillRect(46, 160, 5, 2);
  ctx.fillRect(46, 157, 2, 5);
  ctx.fillRect(205, 160, 5, 2);
  ctx.fillRect(208, 157, 2, 5);

  // Blit the 160x128 Mode 3 3D framebuffer
  ctx.drawImage(offCanvas, 48, 32);

  if (state.llmGenerating) {
    drawPixelText(ctx, "WRITING 3D CODE...", 74, 92, "#38e8ff", 6);
  }

  // Bottom 3-row Syntax-Colored Bytecode Box (y=165..198)
  ctx.fillStyle = "#080b16";
  ctx.fillRect(6, 166, 244, 34);
  ctx.strokeStyle = "#314166";
  ctx.strokeRect(6.5, 166.5, 243, 33);

  // Draw up to 3 wrapped lines of opcodes
  const prog = state.prog;
  const activePc = getActivePc();
  let row = 0;
  let colX = 18;
  drawPixelText(ctx, ">", 10, 169, "#4ade80", 6);

  // Keep window scrolled toward the tail when streaming
  let startIdx = 0;
  if (prog.length > 18) {
    startIdx = Math.max(0, prog.length - 18);
  }
  for (let i = startIdx; i < prog.length && row < 3; i++) {
    const op = prog[i];
    const mnem = OP_HUD_NAMES[op] || "OP";
    const tokW = (mnem.length + 1) * 6;
    if (colX + tokW > 246) {
      row++;
      colX = 11;
      if (row >= 3) break;
    }
    const yPos = 169 + row * 10;
    if (i === activePc && !state.llmGenerating) {
      ctx.fillStyle = "rgba(250, 204, 21, 0.25)";
      ctx.fillRect(colX - 1, yPos - 1, mnem.length * 6 + 1, 9);
    }
    drawPixelText(ctx, mnem, colX, yPos, opHudColor(op), 6);
    colX += tokW;
  }

  // Telemetry Footer Line (y=203)
  const telStr = `V:${pad3(nVerts)} T:${pad3(nTris)} OP:${String(prog.length).padStart(2, "0")} ${fpsStr} FPS`;
  drawPixelText(ctx, telStr, 10, 203, "#94a3b8", 6);

  // Compact Controls Strip (y=214)
  drawPixelText(ctx, "D:3D  A:NEW  Y:BLD  X:WIR  B:RST  ST:SPN", 7, 214, "#64748b", 6);
}

function getActivePc() {
  if (!state.fullMesh || !state.fullMesh.trace || state.scrubStep <= 0) return -1;
  const idx = Math.min(state.scrubStep, state.fullMesh.trace.length) - 1;
  return state.fullMesh.trace[idx].pc;
}

function renderViewport() {
  if (!state.model || !els.canvas) return;
  const ctx = els.canvas.getContext("2d");

  const yaw = ((Math.round(state.yawFloat) % 256) + 256) % 256;
  const pitch = ((Math.round(state.pitchFloat) % 256) + 256) % 256;

  if (state.llmGenerating || !state.activeMesh) {
    fbBuf.fill(0);
    state.visibleTris = 0;
    state.pixelsDrawn = 0;
  } else {
    const res = renderMesh(state.activeMesh, state.model, {
      yawIdx: yaw,
      pitchIdx: pitch,
      camDist: state.camDist,
      wireframe: state.wireframe,
      outFb: fbBuf,
    });
    state.visibleTris = res.visibleTris;
    state.pixelsDrawn = res.pixelsDrawn;
    // Realistic GSU-2 hardware framerate model (3 VBlanks = 20 FPS, 4 VBlanks = 15 FPS)
    const vbl = res.visibleTris > 36 || res.pixelsDrawn > 4200 ? 4 : 3;
    state.estFps = 60.0 / vbl;
  }

  blitFbToImageData(fbBuf, state.model, state.promptId, offImg);
  offCtx.putImageData(offImg, 0, 0);

  if (state.viewHud) {
    if (els.canvas.width !== 256 || els.canvas.height !== 224) {
      els.canvas.width = 256;
      els.canvas.height = 224;
    }
    drawHudFrame(ctx);
  } else {
    if (els.canvas.width !== CANVAS_W || els.canvas.height !== CANVAS_H) {
      els.canvas.width = CANVAS_W;
      els.canvas.height = CANVAS_H;
    }
    ctx.drawImage(offCanvas, 0, 0);
  }
}

// =============================================================================
// Generation, Compilation & CSG Step Scrubber
// =============================================================================

function startGeneration({ promptId = state.promptId, seed = state.seed, instant = !state.paceReal } = {}) {
  if (!state.model) return;
  state.promptId = ((promptId % PROMPT_META.length) + PROMPT_META.length) % PROMPT_META.length;
  state.seed = ((seed % 65536) + 65536) % 65536;
  if (state.seed === 0) state.seed = 1;

  state.scrubPlaying = false;
  syncPromptUI();
  renderPalettePanel();

  const session = createLlmSession(state.model, state.promptId, state.seed);
  state.llmSession = session;
  state.prog = [];
  state.fullMesh = null;
  state.activeMesh = null;
  state.scrubStep = 0;

  if (instant) {
    while (!session.done) {
      stepLlmSession(session);
    }
    state.prog = session.prog.slice();
    state.llmGenerating = false;
    finishGeneration();
  } else {
    state.llmGenerating = true;
    state.llmAccumMs = 0;
    updateScrubberUI();
  }
}

function finishGeneration() {
  state.llmGenerating = false;
  state.fullMesh = compileMesh(state.prog, state.model, { recordTrace: true });
  state.scrubStep = state.fullMesh.vmSteps;
  state.activeMesh = state.fullMesh;
  updateScrubberUI();
  renderViewport();
}

function setScrubStep(step) {
  if (!state.fullMesh || !state.model) return;
  const maxS = state.fullMesh.vmSteps;
  state.scrubStep = Math.max(0, Math.min(maxS, step));
  if (state.scrubStep >= maxS) {
    state.activeMesh = state.fullMesh;
  } else {
    state.activeMesh = compileMesh(state.prog, state.model, { maxSteps: state.scrubStep });
  }
  updateScrubberUI();
  renderViewport();
}

function replayCsgBuild() {
  if (state.llmGenerating) {
    // Finish LLM streaming first, then replay CSG build
    while (state.llmSession && !state.llmSession.done) {
      stepLlmSession(state.llmSession);
    }
    state.prog = state.llmSession ? state.llmSession.prog.slice() : state.prog;
    finishGeneration();
  }
  if (!state.fullMesh) return;
  state.scrubStep = 0;
  state.scrubPlaying = true;
  state.scrubAccumMs = 0;
  setScrubStep(0);
}

function updateScrubberUI() {
  const maxS = state.fullMesh ? state.fullMesh.vmSteps : state.prog.length;
  els.scrubber.max = String(Math.max(1, maxS));
  els.scrubber.value = String(state.scrubStep);

  if (state.llmGenerating) {
    els.scrubStepBadge.textContent = `Writing ${state.prog.length} B…`;
  } else {
    els.scrubStepBadge.textContent = `Step ${state.scrubStep} / ${maxS}`;
  }

  els.btnScrubPlay.classList.toggle("active", state.scrubPlaying);
  els.btnScrubPlay.setAttribute("aria-pressed", state.scrubPlaying ? "true" : "false");
  els.btnScrubPlay.innerHTML = state.scrubPlaying
    ? '<span aria-hidden="true">❚❚</span><span>Pause</span>'
    : '<span aria-hidden="true">▶</span><span>Build</span>';

  // Render clickable bytecode chips
  const trace = state.fullMesh && state.fullMesh.trace ? state.fullMesh.trace : [];
  const activePc = getActivePc();
  const executedPcs = new Set();
  for (let i = 0; i < Math.min(state.scrubStep, trace.length); i++) {
    executedPcs.add(trace[i].pc);
  }

  // Build chip elements only when program changes or highlight updates
  const frag = document.createDocumentFragment();
  for (let i = 0; i < state.prog.length; i++) {
    const op = state.prog[i];
    const btn = document.createElement("button");
    btn.type = "button";
    const cat = opCategory(op);
    let cls = `op-chip cat-${cat}`;
    if (!state.llmGenerating) {
      if (i === activePc) cls += " is-active";
      else if (!executedPcs.has(i) && state.scrubStep < maxS) cls += " is-future";
    }
    btn.className = cls;
    btn.textContent = OP_NAMES[op];
    btn.title = `PC #${String(i).padStart(2, "0")}: ${OP_NAMES[op]} (opcode ${op})`;
    btn.dataset.pc = String(i);
    frag.appendChild(btn);
  }
  els.bytecodeChips.replaceChildren(frag);

  // Update VM state readout
  let snap = null;
  if (trace.length > 0 && state.scrubStep > 0) {
    snap = trace[Math.min(state.scrubStep, trace.length) - 1];
  }
  const px = snap ? snap.px : 0;
  const py = snap ? snap.py : 0;
  const pz = snap ? snap.pz : 0;
  const sx = snap ? snap.sx : 12;
  const sy = snap ? snap.sy : 12;
  const sz = snap ? snap.sz : 12;
  const rotDeg = (snap ? snap.rotY : 0) * 15;
  const mir = snap ? snap.mirrorX === 1 : false;
  const nv = state.activeMesh ? state.activeMesh.nVerts : 0;
  const nt = state.activeMesh ? state.activeMesh.nTris : 0;

  els.vmPos.textContent = `(${px}, ${py}, ${pz})`;
  els.vmScale.textContent = `${sx} · ${sy} · ${sz}`;
  els.vmYaw.textContent = `${rotDeg}°`;
  els.vmMirrorPill.textContent = mir ? "MIR+" : "MIR−";
  els.vmMirrorPill.classList.toggle("is-on", mir);
  els.vmMeshCounts.textContent = `${nv} V · ${nt} T`;

  // 4-deep stack slots
  const stackSnap = snap ? snap.stackSnap : [];
  const sFrag = document.createDocumentFragment();
  for (let i = 0; i < 4; i++) {
    const slot = document.createElement("div");
    if (i < stackSnap.length) {
      const f = stackSnap[i];
      slot.className = "stack-slot filled";
      slot.textContent = `${f.px},${f.py},${f.pz}`;
      slot.title = `Stack[${i}]: pos=(${f.px},${f.py},${f.pz}) scale=(${f.sx},${f.sy},${f.sz}) yaw=${f.rotY * 15}°`;
    } else {
      slot.className = "stack-slot";
      slot.textContent = `S${i} · —`;
    }
    sFrag.appendChild(slot);
  }
  els.vmStackSlots.replaceChildren(sFrag);

  // REP loop indicator
  if (snap && snap.loopActive) {
    els.vmLoopPill.textContent = `${snap.loopRem} left`;
    els.vmLoopPill.classList.add("active");
  } else {
    els.vmLoopPill.textContent = "Idle";
    els.vmLoopPill.classList.remove("active");
  }
}

// =============================================================================
// 6x16 Lambertian Material Palette Inspector
// =============================================================================

function renderPalettePanel() {
  if (!state.model) return;
  const meta = PROMPT_META[state.promptId];
  const pal = state.model.palettes[state.promptId];
  const bg555 = state.model.bgColors[state.promptId];

  els.paletteTitle.textContent = `${meta.short} · 6 × 16-Shade Palette`;
  els.paletteSubtitle.textContent = `BG ${bgr555ToHex(bg555).toUpperCase()} · CGRAM 32..127`;

  const frag = document.createDocumentFragment();
  for (let m = 0; m < 6; m++) {
    const row = document.createElement("div");
    row.className = "mat-ramp-row";

    const lbl = document.createElement("div");
    lbl.className = "mat-ramp-lbl";
    lbl.innerHTML = `<strong>MAT_${m}</strong>`;
    lbl.title = meta.matLabels[m];
    row.appendChild(lbl);

    const strip = document.createElement("div");
    strip.className = "mat-ramp-strip";
    for (let s = 0; s < 16; s++) {
      const c555 = pal[m * 16 + s];
      const hex = bgr555ToHex(c555);
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "mat-shade-cell";
      cell.style.background = hex;
      cell.setAttribute("aria-label", `${meta.matLabels[m]} shade ${s}: ${hex}`);
      const showInfo = () => {
        els.paletteReadout.innerHTML = `<span class="palette-readout-dot" style="background:${hex}"></span><strong>MAT_${m} · ${meta.matLabels[m]}</strong> · Shade ${s}/15 · CGRAM ${32 + m * 16 + s} · <code>${hex.toUpperCase()}</code> (BGR555 <code>$${c555.toString(16).toUpperCase().padStart(4, "0")}</code>)`;
      };
      cell.addEventListener("mouseenter", showInfo);
      cell.addEventListener("focus", showInfo);
      cell.addEventListener("click", showInfo);
      strip.appendChild(cell);
    }
    row.appendChild(strip);
    frag.appendChild(row);
  }
  els.matRamps.replaceChildren(frag);
}

// =============================================================================
// UI Synchronization
// =============================================================================

function syncPromptUI() {
  const btns = els.promptBar.querySelectorAll(".prompt-btn");
  btns.forEach((b) => {
    const active = Number(b.dataset.promptId) === state.promptId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", active ? "true" : "false");
  });
  els.seedDisplay.textContent = "#" + pad3(state.seed);
}

function syncModeUI() {
  els.btnWireToggle.classList.toggle("is-wire", state.wireframe);
  els.btnWireToggle.setAttribute("aria-pressed", state.wireframe ? "true" : "false");
  els.wireChipLabel.textContent = state.wireframe ? "Wireframe" : "Flat Shaded";
  els.padX.classList.toggle("active", state.wireframe);

  els.btnOrbitToggle.classList.toggle("active", state.autoOrbit);
  els.btnOrbitToggle.setAttribute("aria-pressed", state.autoOrbit ? "true" : "false");
  els.padStart.classList.toggle("active", state.autoOrbit);

  els.btnPaceReal.classList.toggle("active", state.paceReal);
  els.btnPaceInstant.classList.toggle("active", !state.paceReal);

  els.btnViewHud.classList.toggle("active", state.viewHud);
  els.btnViewRaw.classList.toggle("active", !state.viewHud);
  els.viewportFrame.classList.toggle("is-raw", !state.viewHud);

  els.btnCrtToggle.classList.toggle("active", state.crtOn);
  els.btnCrtToggle.setAttribute("aria-pressed", state.crtOn ? "true" : "false");
  els.viewportFrame.classList.toggle("crt-on", state.crtOn);
}

// =============================================================================
// Animation Loop (Real-Time 3D Orbit + Streaming + CSG Build Playback)
// =============================================================================

let lastTime = performance.now();

function tick(now) {
  const dt = Math.min(60, now - lastTime);
  lastTime = now;

  // 1. Stream Engine A tokens in Real 21 MHz Pace
  if (state.llmGenerating && state.llmSession) {
    state.llmAccumMs += dt;
    let stepped = false;
    while (state.llmAccumMs >= state.llmTokenIntervalMs && !state.llmSession.done) {
      state.llmAccumMs -= state.llmTokenIntervalMs;
      stepLlmSession(state.llmSession);
      state.prog = state.llmSession.prog.slice();
      stepped = true;
    }
    if (state.llmSession.done) {
      finishGeneration();
    } else if (stepped) {
      updateScrubberUI();
    }
  }

  // 2. Step-by-step 3D CSG Build playback
  if (state.scrubPlaying && state.fullMesh) {
    state.scrubAccumMs += dt;
    if (state.scrubAccumMs >= state.scrubIntervalMs) {
      state.scrubAccumMs = 0;
      if (state.scrubStep < state.fullMesh.vmSteps) {
        setScrubStep(state.scrubStep + 1);
      } else {
        state.scrubPlaying = false;
        updateScrubberUI();
      }
    }
  }

  // 3. Camera orbit from D-Pad or Auto Orbit turntable
  const dpadSpeed = (dt / 1000) * 84;
  if (state.held.left) state.yawFloat -= dpadSpeed;
  if (state.held.right) state.yawFloat += dpadSpeed;
  if (state.held.up) state.pitchFloat = Math.max(-52, Math.min(52, state.pitchFloat - dpadSpeed * 0.7));
  if (state.held.down) state.pitchFloat = Math.max(-52, Math.min(52, state.pitchFloat + dpadSpeed * 0.7));

  if (
    state.autoOrbit &&
    !state.dragging &&
    !state.held.left &&
    !state.held.right &&
    !state.llmGenerating
  ) {
    state.yawFloat += (dt / 1000) * 28; // smooth 15-20 FPS turntable cadence
  }

  renderViewport();
  requestAnimationFrame(tick);
}

// =============================================================================
// Wiring Controls, Drag/Touch Orbit & Architecture Tabs
// =============================================================================

function flashBtn(el) {
  if (!el) return;
  el.classList.add("pressed");
  setTimeout(() => el.classList.remove("pressed"), 140);
}

function bindHold(el, dir) {
  const down = (e) => {
    e.preventDefault();
    state.held[dir] = true;
    el.classList.add("pressed");
  };
  const up = () => {
    state.held[dir] = false;
    el.classList.remove("pressed");
  };
  el.addEventListener("pointerdown", down);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
  el.addEventListener("pointerleave", up);
}

function setupControls() {
  // Build 6 prompt buttons
  const frag = document.createDocumentFragment();
  for (const meta of PROMPT_META) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "prompt-btn";
    btn.dataset.promptId = String(meta.id);
    btn.innerHTML = `<span class="prompt-name">${meta.short}</span><span class="prompt-sub">${meta.sub}</span>`;
    btn.addEventListener("click", () => {
      startGeneration({ promptId: meta.id, seed: meta.showcaseSeed });
    });
    frag.appendChild(btn);
  }
  els.promptBar.replaceChildren(frag);

  // Seed & Deck Toolbar
  els.btnSeedPrev.addEventListener("click", () => {
    startGeneration({ seed: state.seed > 1 ? state.seed - 1 : 99 });
  });
  els.btnSeedNext.addEventListener("click", () => {
    startGeneration({ seed: state.seed + 1 });
  });
  els.btnSeedNew.addEventListener("click", () => {
    flashBtn(els.padA);
    startGeneration({ seed: state.seed + 1 });
  });

  els.btnWireToggle.addEventListener("click", () => {
    state.wireframe = !state.wireframe;
    syncModeUI();
  });
  els.btnOrbitToggle.addEventListener("click", () => {
    state.autoOrbit = !state.autoOrbit;
    syncModeUI();
  });

  // Viewport direct drag/touch orbit + wheel zoom
  els.viewportFrame.addEventListener("pointerdown", (e) => {
    state.dragging = true;
    state.dragLastX = e.clientX;
    state.dragLastY = e.clientY;
    els.viewportFrame.classList.add("is-dragging");
    els.viewportFrame.setPointerCapture(e.pointerId);
  });

  els.viewportFrame.addEventListener("pointermove", (e) => {
    if (!state.dragging) return;
    const dx = e.clientX - state.dragLastX;
    const dy = e.clientY - state.dragLastY;
    state.dragLastX = e.clientX;
    state.dragLastY = e.clientY;
    state.yawFloat += dx * 0.55;
    state.pitchFloat = Math.max(-52, Math.min(52, state.pitchFloat + dy * 0.45));
  });

  const endDrag = () => {
    state.dragging = false;
    els.viewportFrame.classList.remove("is-dragging");
  };
  els.viewportFrame.addEventListener("pointerup", endDrag);
  els.viewportFrame.addEventListener("pointercancel", endDrag);

  els.viewportFrame.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      state.camDist = Math.max(
        MIN_CAM_DIST,
        Math.min(MAX_CAM_DIST, state.camDist + Math.round(e.deltaY * 14))
      );
    },
    { passive: false }
  );

  // SNES Gamepad
  bindHold(els.padUp, "up");
  bindHold(els.padDown, "down");
  bindHold(els.padLeft, "left");
  bindHold(els.padRight, "right");

  els.padL.addEventListener("click", () => {
    flashBtn(els.padL);
    const nextP = (state.promptId + PROMPT_META.length - 1) % PROMPT_META.length;
    startGeneration({ promptId: nextP, seed: PROMPT_META[nextP].showcaseSeed });
  });
  els.padR.addEventListener("click", () => {
    flashBtn(els.padR);
    const nextP = (state.promptId + 1) % PROMPT_META.length;
    startGeneration({ promptId: nextP, seed: PROMPT_META[nextP].showcaseSeed });
  });
  els.padSelect.addEventListener("click", () => {
    flashBtn(els.padSelect);
    const nextP = (state.promptId + 1) % PROMPT_META.length;
    startGeneration({ promptId: nextP, seed: PROMPT_META[nextP].showcaseSeed });
  });
  els.padStart.addEventListener("click", () => {
    state.autoOrbit = !state.autoOrbit;
    syncModeUI();
  });
  els.padA.addEventListener("click", () => {
    flashBtn(els.padA);
    startGeneration({ seed: state.seed + 1 });
  });
  els.padY.addEventListener("click", () => {
    flashBtn(els.padY);
    replayCsgBuild();
  });
  els.padX.addEventListener("click", () => {
    flashBtn(els.padX);
    state.wireframe = !state.wireframe;
    syncModeUI();
  });
  els.padB.addEventListener("click", () => {
    flashBtn(els.padB);
    state.yawFloat = DEFAULT_YAW;
    state.pitchFloat = DEFAULT_PITCH;
    state.camDist = DEFAULT_CAM_DIST;
  });

  // Display bar
  els.btnPaceReal.addEventListener("click", () => {
    state.paceReal = true;
    syncModeUI();
  });
  els.btnPaceInstant.addEventListener("click", () => {
    state.paceReal = false;
    syncModeUI();
  });
  els.btnViewHud.addEventListener("click", () => {
    state.viewHud = true;
    syncModeUI();
  });
  els.btnViewRaw.addEventListener("click", () => {
    state.viewHud = false;
    syncModeUI();
  });
  els.btnCrtToggle.addEventListener("click", () => {
    state.crtOn = !state.crtOn;
    syncModeUI();
  });

  // Step Scrubber
  els.scrubber.addEventListener("input", () => {
    state.scrubPlaying = false;
    setScrubStep(Number(els.scrubber.value));
  });
  els.btnScrubPlay.addEventListener("click", () => {
    if (state.scrubPlaying) {
      state.scrubPlaying = false;
      updateScrubberUI();
    } else {
      if (state.fullMesh && state.scrubStep >= state.fullMesh.vmSteps) {
        replayCsgBuild();
      } else {
        state.scrubPlaying = true;
        state.scrubAccumMs = 0;
        updateScrubberUI();
      }
    }
  });
  els.bytecodeChips.addEventListener("click", (e) => {
    const chip = e.target.closest(".op-chip");
    if (!chip || !state.fullMesh || !state.fullMesh.trace) return;
    const pc = Number(chip.dataset.pc);
    const hit = state.fullMesh.trace.find((t) => t.pc === pc);
    if (hit) {
      state.scrubPlaying = false;
      setScrubStep(hit.step);
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
    const k = e.key.toLowerCase();
    if (k === "arrowleft") { e.preventDefault(); state.held.left = true; els.padLeft.classList.add("pressed"); }
    else if (k === "arrowright") { e.preventDefault(); state.held.right = true; els.padRight.classList.add("pressed"); }
    else if (k === "arrowup") { e.preventDefault(); state.held.up = true; els.padUp.classList.add("pressed"); }
    else if (k === "arrowdown") { e.preventDefault(); state.held.down = true; els.padDown.classList.add("pressed"); }
    else if (k === "a") { flashBtn(els.padA); startGeneration({ seed: state.seed + 1 }); }
    else if (k === "y") { flashBtn(els.padY); replayCsgBuild(); }
    else if (k === "x") { flashBtn(els.padX); state.wireframe = !state.wireframe; syncModeUI(); }
    else if (k === "b") {
      flashBtn(els.padB);
      state.yawFloat = DEFAULT_YAW;
      state.pitchFloat = DEFAULT_PITCH;
      state.camDist = DEFAULT_CAM_DIST;
    }
    else if (k === " ") {
      e.preventDefault();
      state.autoOrbit = !state.autoOrbit;
      syncModeUI();
    }
  });

  window.addEventListener("keyup", (e) => {
    const k = e.key.toLowerCase();
    if (k === "arrowleft") { state.held.left = false; els.padLeft.classList.remove("pressed"); }
    else if (k === "arrowright") { state.held.right = false; els.padRight.classList.remove("pressed"); }
    else if (k === "arrowup") { state.held.up = false; els.padUp.classList.remove("pressed"); }
    else if (k === "arrowdown") { state.held.down = false; els.padDown.classList.remove("pressed"); }
  });

  // Architecture Tabs [ Visual Pipeline | Inside the Assembly ]
  const tabs = document.querySelectorAll(".arch-tab");
  const panelVisual = document.getElementById("arch-panel-visual");
  const panelAsm = document.getElementById("arch-panel-assembly");
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.archTab;
      tabs.forEach((t) => {
        const active = t.dataset.archTab === target;
        t.classList.toggle("active", active);
        t.setAttribute("aria-selected", active ? "true" : "false");
      });
      const showAsm = target === "assembly";
      panelVisual.hidden = showAsm;
      panelVisual.classList.toggle("is-active", !showAsm);
      panelAsm.hidden = !showAsm;
      panelAsm.classList.toggle("is-active", showAsm);
      if (showAsm && codeTourCtrl && codeTourCtrl.onShow) {
        codeTourCtrl.onShow();
      }
    });
  });
}

// =============================================================================
// Boot
// =============================================================================

async function init() {
  els = {
    promptBar: document.getElementById("prompt-bar"),
    btnSeedPrev: document.getElementById("btn-seed-prev"),
    btnSeedNext: document.getElementById("btn-seed-next"),
    btnSeedNew: document.getElementById("btn-seed-new"),
    seedDisplay: document.getElementById("seed-display"),
    btnWireToggle: document.getElementById("btn-wire-toggle"),
    wireChipLabel: document.getElementById("wire-chip-label"),
    btnOrbitToggle: document.getElementById("btn-orbit-toggle"),
    viewportFrame: document.getElementById("viewport-frame"),
    canvas: document.getElementById("mesh3d-canvas"),
    loadingOverlay: document.getElementById("loading-overlay"),
    padL: document.getElementById("pad-l"),
    padR: document.getElementById("pad-r"),
    padUp: document.getElementById("pad-up"),
    padDown: document.getElementById("pad-down"),
    padLeft: document.getElementById("pad-left"),
    padRight: document.getElementById("pad-right"),
    padSelect: document.getElementById("pad-select"),
    padStart: document.getElementById("pad-start"),
    padX: document.getElementById("pad-x"),
    padY: document.getElementById("pad-y"),
    padA: document.getElementById("pad-a"),
    padB: document.getElementById("pad-b"),
    btnPaceReal: document.getElementById("btn-pace-real"),
    btnPaceInstant: document.getElementById("btn-pace-instant"),
    btnViewHud: document.getElementById("btn-view-hud"),
    btnViewRaw: document.getElementById("btn-view-raw"),
    btnCrtToggle: document.getElementById("btn-crt-toggle"),
    scrubber: document.getElementById("vm-scrubber"),
    btnScrubPlay: document.getElementById("btn-scrub-play"),
    scrubStepBadge: document.getElementById("scrub-step-badge"),
    bytecodeChips: document.getElementById("bytecode-chips"),
    vmPos: document.getElementById("vm-pos"),
    vmScale: document.getElementById("vm-scale"),
    vmYaw: document.getElementById("vm-yaw"),
    vmMirrorPill: document.getElementById("vm-mirror-pill"),
    vmMeshCounts: document.getElementById("vm-mesh-counts"),
    vmStackSlots: document.getElementById("vm-stack-slots"),
    vmLoopPill: document.getElementById("vm-loop-pill"),
    paletteTitle: document.getElementById("palette-title"),
    paletteSubtitle: document.getElementById("palette-subtitle"),
    matRamps: document.getElementById("mat-ramps"),
    paletteReadout: document.getElementById("palette-readout"),
  };

  setupControls();
  syncModeUI();

  try {
    const resp = await fetch("./ml/out/mesh3d_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const buf = await resp.arrayBuffer();
    state.model = unpackModel(buf);

    // Boot straight into a crisp rendered Starfighter so the hero looks alive immediately!
    startGeneration({ promptId: 0, seed: 1, instant: true });
    els.loadingOverlay.classList.add("hidden");

    // Initialize visual explainer & assembly walkthrough
    explainerCtrl = createMesh3dExplainer(state.model);
    codeTourCtrl = createMesh3dCodeTour(document.getElementById("code-tour-root"), state.model);

    requestAnimationFrame(tick);
  } catch (err) {
    els.loadingOverlay.textContent = `Failed to load mesh3d_llm.bin: ${err.message}`;
  }
}

init();
