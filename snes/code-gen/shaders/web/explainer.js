/**
 * Visual Pipeline & Interactive Stack-VM Step Visualizer
 *
 * Drives the Visual Pipeline tab:
 *   1. Live 4-Stage Self-Coding Pipeline (Prompt -> MinGRU Top-8 -> DTC Compiler -> Mode 3 Shader)
 *   2. Interactive Stack-VM Step Visualizer (step opcode-by-opcode with live 80x64 field + pixel probe + 8-slot stack)
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  VIBE_NAMES,
  VIBE_META,
  OP_NAMES,
  initLfsr,
  renderVmFrame,
  blitVmRaw160,
  execVmPixel,
} from "./dsfx.js";

function escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

export function createVisualExplainer({ onSelectVibe } = {}) {
  const dom = {
    vibePills: document.getElementById("pipe-vibe-pills"),
    meta0: document.getElementById("pipe-meta-0"),
    meta1: document.getElementById("pipe-meta-1"),
    meta2: document.getElementById("pipe-meta-2"),
    meta3: document.getElementById("pipe-meta-3"),
    vibeBox: document.getElementById("pipe-vibe-box"),
    llmCanvas: document.getElementById("pipe-stage-llm"),
    dtcBox: document.getElementById("pipe-dtc-box"),
    shaderCanvas: document.getElementById("pipe-stage-shader"),

    stepPrev: document.getElementById("vm-step-prev"),
    stepPlay: document.getElementById("vm-step-play"),
    stepNext: document.getElementById("vm-step-next"),
    tokenStrip: document.getElementById("vm-token-strip"),
    fieldFrame: document.getElementById("vm-field-frame"),
    stepCanvas: document.getElementById("vm-step-canvas"),
    probeCoord: document.getElementById("vm-probe-coord"),
    opName: document.getElementById("vm-op-name"),
    opHandler: document.getElementById("vm-op-handler"),
    opExpr: document.getElementById("vm-op-expr"),
    opDesc: document.getElementById("vm-op-desc"),
    stackDepth: document.getElementById("vm-stack-depth"),
    stackSlots: document.getElementById("vm-stack-slots"),
    probeGrid: document.getElementById("vm-probe-grid"),
  };

  if (!dom.stepCanvas || !dom.shaderCanvas) {
    return {
      setModel() {},
      setShader() {},
      setTime() {},
      setVisible() {},
      selectStep() {},
    };
  }

  const shaderCtx = dom.shaderCanvas.getContext("2d", { alpha: false });
  const shaderImg = shaderCtx.createImageData(160, 128);
  const shaderRgba = new Uint32Array(shaderImg.data.buffer);
  const shaderFb = new Uint8Array(VM_PIXELS);

  const stepCtx = dom.stepCanvas.getContext("2d", { alpha: false });
  const stepImg = stepCtx.createImageData(160, 128);
  const stepRgba = new Uint32Array(stepImg.data.buffer);
  const stepFb = new Uint8Array(VM_PIXELS);

  const st = {
    model: null,
    vibeId: 0,
    seed: 0,
    prog: [],
    stepDetails: [],
    analysis: null,
    time: 0,
    visible: true,

    activeStep: 0,
    playing: false,
    playTimer: 0,
    probeX: 48,
    probeY: 28,
    draggingProbe: false,
  };

  function buildVibePills() {
    if (!dom.vibePills) return;
    dom.vibePills.innerHTML = "";
    VIBE_META.forEach((vm, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "seg-btn" + (idx === st.vibeId ? " active" : "");
      btn.textContent = vm.label;
      btn.addEventListener("click", () => {
        if (onSelectVibe) onSelectVibe(idx);
      });
      dom.vibePills.appendChild(btn);
    });
  }

  function syncVibePills() {
    if (!dom.vibePills) return;
    const btns = dom.vibePills.querySelectorAll(".seg-btn");
    btns.forEach((b, i) => b.classList.toggle("active", i === st.vibeId));
  }

  function renderStage0Prompt() {
    if (!st.model || !dom.vibeBox) return;
    const vibeName = VIBE_NAMES[st.vibeId] || "PLASMA";
    const lfsr = initLfsr(st.vibeId, st.seed);
    const palHex = st.model.palettesHex[st.vibeId];

    // Smooth CSS linear-gradient sampling 12 stops across indices 4..255
    const stops = [];
    for (let i = 0; i <= 11; i++) {
      const idx = 4 + Math.round((i / 11) * 251);
      stops.push(`${palHex[idx]} ${Math.round((i / 11) * 100)}%`);
    }

    dom.meta0.textContent = `Token #${32 + st.vibeId}`;
    dom.vibeBox.innerHTML = `
      <div class="stage-prompt-tok">&lt;${vibeName}&gt;</div>
      <div class="stage-vibe-rows">
        <div class="stage-vibe-row"><span>Seed</span><strong>#${String(st.seed).padStart(4, "0")}</strong></div>
        <div class="stage-vibe-row"><span>LFSR Init</span><strong>$${lfsr.toString(16).toUpperCase().padStart(4, "0")}</strong></div>
        <div class="stage-vibe-row"><span>Palette</span><strong>252 BGR555</strong></div>
      </div>
      <div class="stage-pal-bar" style="background: linear-gradient(90deg, ${stops.join(", ")})"></div>
    `;
  }

  function renderStage1Llm() {
    if (!dom.llmCanvas) return;
    const ctx = dom.llmCanvas.getContext("2d");
    const w = dom.llmCanvas.width;
    const h = dom.llmCanvas.height;
    ctx.fillStyle = "#080a10";
    ctx.fillRect(0, 0, w, h);

    let detail = st.stepDetails[st.activeStep] || st.stepDetails[st.stepDetails.length - 1];
    if (detail && (detail.outTok === 30 || detail.forcedHalt) && st.stepDetails.length > 2) {
      // On HALT, showcase the richest branching step in the shader so the Top-8 bars are vivid
      let best = detail;
      let bestScore = -1;
      for (const d of st.stepDetails) {
        if (!d.top8 || d.top8.length < 2) continue;
        const activeCount = d.top8.filter((c) => c.prob >= 0.05).length;
        const score = activeCount * 10 - d.top8[0].prob * 5;
        if (score > bestScore) {
          bestScore = score;
          best = d;
        }
      }
      detail = best;
    }
    if (!detail) return;

    dom.meta1.textContent = `Step ${detail.step + 1}/${Math.max(1, st.prog.length)}`;

    ctx.fillStyle = "#98a2b3";
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(`IN: ${OP_NAMES[detail.inTok] || "?"} → TOP-8`, 8, 15);

    if (detail.forcedHalt || !detail.top8 || detail.top8.length === 0) {
      ctx.fillStyle = "#f2c14e";
      ctx.font = "bold 11px ui-monospace, monospace";
      ctx.fillText("Max length → HALT", 8, 46);
      return;
    }

    const rowH = 18;
    const y0 = 24;
    const barX = 48;
    const maxBarW = w - 92;

    detail.top8.forEach((cand, idx) => {
      const y = y0 + idx * rowH;
      const isWinner = cand.tok === detail.outTok;
      const barW = Math.max(2, Math.round(cand.prob * maxBarW));

      ctx.fillStyle = isWinner ? "#f2c14e" : "#cbd5e1";
      ctx.font = isWinner ? "bold 10px ui-monospace, monospace" : "10px ui-monospace, monospace";
      ctx.fillText(cand.name, 8, y + 12);

      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.fillRect(barX, y + 3, maxBarW, 11);

      ctx.fillStyle = isWinner ? "#f2c14e" : "#6366f1";
      ctx.fillRect(barX, y + 3, barW, 11);

      ctx.fillStyle = isWinner ? "#f2c14e" : "#98a2b3";
      ctx.font = "9.5px ui-monospace, monospace";
      ctx.fillText(`${Math.round(cand.prob * 100)}%`, barX + maxBarW + 5, y + 12);
    });
  }

  function renderStage2Dtc() {
    if (!dom.dtcBox || !st.analysis) return;
    const items = st.analysis.items;
    const fusedCount = st.analysis.dtcStream.filter((d) => d.fused).length;
    dom.meta2.textContent = `${fusedCount} fused`;

    const rows = items.slice(0, 10).map((it) => {
      const h = it.emitted[it.emitted.length - 1] || { handler: "—", fused: false };
      return `
        <div class="dtc-mini-row${h.fused ? " fused" : ""}">
          <span class="dtc-mini-op">${escHtml(it.name)}</span>
          <span class="dtc-mini-fn">${escHtml(h.handler)}</span>
          <span class="dtc-mini-sp">sp:${it.spAfter}</span>
        </div>
      `;
    });
    if (items.length > 10) {
      rows.push(`<div class="dtc-mini-row"><span class="dtc-mini-op">…</span><span class="dtc-mini-fn">+${items.length - 10} more handlers</span><span class="dtc-mini-sp">DTC</span></div>`);
    }
    dom.dtcBox.innerHTML = rows.join("");
  }

  function renderStage3Shader() {
    if (!st.model || st.prog.length === 0) return;
    renderVmFrame(st.prog, st.time, st.model, shaderFb, -1);
    blitVmRaw160(shaderFb, st.model.palettesRgba[st.vibeId], shaderRgba);
    shaderCtx.putImageData(shaderImg, 0, 0);
    dom.meta3.textContent = `T=${st.time}`;
  }

  function renderTokenStrip() {
    if (!dom.tokenStrip || !st.analysis) return;
    dom.tokenStrip.innerHTML = "";
    st.analysis.items.forEach((it, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "vm-tok-btn" + (idx < st.activeStep ? " done" : "") + (idx === st.activeStep ? " active" : "");
      btn.textContent = `${idx + 1}:${it.name}`;
      btn.addEventListener("click", () => {
        setPlaying(false);
        selectStep(idx);
      });
      dom.tokenStrip.appendChild(btn);
    });
  }

  function renderStepperVisual() {
    if (!st.model || !st.analysis || st.analysis.items.length === 0) return;
    const idx = Math.max(0, Math.min(st.analysis.items.length - 1, st.activeStep));
    st.activeStep = idx;
    const item = st.analysis.items[idx];

    // 1. Render intermediate 80x64 field up to opcode idx
    renderVmFrame(st.prog, st.time, st.model, stepFb, idx);
    blitVmRaw160(stepFb, st.model.palettesRgba[st.vibeId], stepRgba);
    stepCtx.putImageData(stepImg, 0, 0);

    // Draw crisp pixel probe reticle on 160x128 canvas
    const cx = st.probeX * 2 + 1;
    const cy = st.probeY * 2 + 1;
    stepCtx.strokeStyle = "rgba(0,0,0,0.85)";
    stepCtx.lineWidth = 3;
    stepCtx.beginPath();
    stepCtx.moveTo(cx - 8, cy); stepCtx.lineTo(cx + 8, cy);
    stepCtx.moveTo(cx, cy - 8); stepCtx.lineTo(cx, cy + 8);
    stepCtx.stroke();
    stepCtx.strokeStyle = "#f2c14e";
    stepCtx.lineWidth = 1.5;
    stepCtx.beginPath();
    stepCtx.moveTo(cx - 7, cy); stepCtx.lineTo(cx + 7, cy);
    stepCtx.moveTo(cx, cy - 7); stepCtx.lineTo(cx, cy + 7);
    stepCtx.stroke();
    stepCtx.strokeRect(st.probeX * 2 - 1, st.probeY * 2 - 1, 4, 4);

    // 2. Trace exact pixel stack values
    const pxRes = execVmPixel(st.prog, st.probeX, st.probeY, st.time, st.model, idx, true);
    const snap = pxRes.trace[pxRes.trace.length - 1] || { sp: 0, tos: 0, stack: [] };
    const colorIdx = pxRes.colorIdx;
    const colorHex = st.model.palettesHex[st.vibeId][colorIdx];

    // 3. Update UI banner & token strip highlight
    const btns = dom.tokenStrip.querySelectorAll(".vm-tok-btn");
    btns.forEach((b, i) => {
      b.classList.toggle("done", i < idx);
      b.classList.toggle("active", i === idx);
    });

    const primaryHandler = item.emitted[item.emitted.length - 1];
    dom.opName.textContent = `#${idx + 1} · ${item.name}`;
    dom.opHandler.textContent = primaryHandler ? `${primaryHandler.handler} (${primaryHandler.note})` : "";
    dom.opExpr.textContent = `TOS = ${item.expr}`;
    dom.opDesc.textContent = item.desc;
    dom.stackDepth.textContent = `sp = ${item.spBefore} → ${item.spAfter} / 8`;
    dom.probeCoord.innerHTML = `Probe <strong>(${st.probeX}, ${st.probeY})</strong> · T=${st.time}`;

    // 4. Render 8-deep hardware stack slots
    const slotsHtml = [];
    for (let s = 0; s < 8; s++) {
      const filled = s < snap.sp;
      const isTos = filled && s === snap.sp - 1;
      const val = filled ? snap.stack[s] : "—";
      const expr = filled && item.stackExprs[s] ? item.stackExprs[s] : "empty";
      const lbl = isTos ? `S[${s}] · R0 TOS` : `S[${s}] · SRAM`;
      slotsHtml.push(`
        <div class="vm-slot${filled ? " filled" : ""}${isTos ? " tos" : ""}">
          <span class="vm-slot-lbl">${lbl}</span>
          <span class="vm-slot-val">${val}</span>
          <span class="vm-slot-expr" title="${escHtml(expr)}">${escHtml(expr)}</span>
        </div>
      `);
    }
    dom.stackSlots.innerHTML = slotsHtml.join("");

    // 5. Probed pixel inputs & output color
    const px = st.probeY * VM_W + st.probeX;
    dom.probeGrid.innerHTML = `
      <div class="vm-probe-cell"><span class="vm-probe-k">XY / Centered</span><span class="vm-probe-v">${st.probeX},${st.probeY} (${st.probeX - 40},${st.probeY - 32})</span></div>
      <div class="vm-probe-cell"><span class="vm-probe-k">RAD · ANG · RINV</span><span class="vm-probe-v">${st.model.radLut[px]} · ${st.model.angLut[px]} · ${st.model.rinvLut[px]}</span></div>
      <div class="vm-probe-cell"><span class="vm-probe-k">Mode 3 Output</span><span class="vm-probe-v"><span class="probe-swatch" style="background:${colorHex}"></span>#${colorIdx} (${colorHex})</span></div>
    `;

    // Sync Stage 1 LLM chart with active step too
    renderStage1Llm();
  }

  function selectStep(idx) {
    if (!st.analysis || st.analysis.items.length === 0) return;
    const len = st.analysis.items.length;
    st.activeStep = ((idx % len) + len) % len;
    renderStepperVisual();
  }

  function setPlaying(on) {
    st.playing = Boolean(on);
    if (st.playTimer) {
      clearInterval(st.playTimer);
      st.playTimer = 0;
    }
    if (dom.stepPlay) {
      dom.stepPlay.classList.toggle("active", st.playing);
      dom.stepPlay.setAttribute("aria-pressed", String(st.playing));
      dom.stepPlay.textContent = st.playing ? "❚❚ Pause" : "▶ Step";
    }
    if (st.playing && st.visible) {
      st.playTimer = setInterval(() => {
        if (!st.visible || !st.analysis || st.analysis.items.length === 0) return;
        selectStep(st.activeStep + 1);
      }, 650);
    }
  }

  function updateProbeFromPointer(e) {
    const rect = dom.fieldFrame.getBoundingClientRect();
    const nx = Math.max(0, Math.min(0.999, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(0.999, (e.clientY - rect.top) / rect.height));
    st.probeX = Math.floor(nx * VM_W);
    st.probeY = Math.floor(ny * VM_H);
    renderStepperVisual();
  }

  dom.stepPrev?.addEventListener("click", () => {
    setPlaying(false);
    selectStep(st.activeStep - 1);
  });
  dom.stepNext?.addEventListener("click", () => {
    setPlaying(false);
    selectStep(st.activeStep + 1);
  });
  dom.stepPlay?.addEventListener("click", () => setPlaying(!st.playing));

  dom.fieldFrame?.addEventListener("pointerdown", (e) => {
    st.draggingProbe = true;
    dom.fieldFrame.setPointerCapture?.(e.pointerId);
    updateProbeFromPointer(e);
  });
  dom.fieldFrame?.addEventListener("pointermove", (e) => {
    if (st.draggingProbe) updateProbeFromPointer(e);
  });
  const endDrag = () => { st.draggingProbe = false; };
  dom.fieldFrame?.addEventListener("pointerup", endDrag);
  dom.fieldFrame?.addEventListener("pointercancel", endDrag);

  buildVibePills();

  return {
    setModel(model) {
      st.model = model;
      syncVibePills();
      renderStage0Prompt();
    },
    setShader({ vibeId, seed, prog, stepDetails, analysis, time }) {
      st.vibeId = vibeId;
      st.seed = seed;
      st.prog = prog ? prog.slice() : [];
      st.stepDetails = stepDetails || [];
      st.analysis = analysis;
      st.time = time ?? st.time;
      st.activeStep = Math.max(0, (analysis?.items.length || 1) - 1);
      syncVibePills();
      renderStage0Prompt();
      renderStage2Dtc();
      renderTokenStrip();
      if (st.visible) {
        renderStage3Shader();
        renderStepperVisual();
      }
    },
    setTime(time) {
      st.time = time;
      if (st.visible && st.model && st.prog.length > 0) {
        renderStage3Shader();
        renderStepperVisual();
      }
    },
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (!st.visible) {
        if (st.playTimer) {
          clearInterval(st.playTimer);
          st.playTimer = 0;
        }
      } else {
        if (st.playing && !st.playTimer) setPlaying(true);
        if (st.model && st.prog.length > 0) {
          renderStage3Shader();
          renderStepperVisual();
        }
      }
    },
    selectStep(idx) {
      setPlaying(false);
      selectStep(idx);
    },
  };
}
