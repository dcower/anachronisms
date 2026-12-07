/**
 * Visual Pipeline & Interactive Mirror/Branch/Loop Explorer
 * for SNES SuperFX AI Turtle v3 (4-Slot Conceptual Fusion + MIRROR_X).
 */

import {
  CANVAS_W,
  CANVAS_H,
  MAX_VM_STEPS,
  SUBJECT_NAMES,
  SUBJECT_LABELS,
  ELEMENT_NAMES,
  ELEMENT_LABELS,
  FORM_HUD_NAMES,
  ACCENT_NAMES,
  OP_NAMES,
  OP_HUD_NAMES,
  opCategory,
  executeTurtle,
  renderFbToImageData,
  createLlmSession,
  stepLlmSession,
} from "./trtl.js";

function drawTurtleMarker(ctx, px, py, ang, glowColor = "#20e8f8") {
  const rad = ((ang * 15 - 90) * Math.PI) / 180;
  ctx.save();
  ctx.translate(px + 0.5, py + 0.5);
  ctx.rotate(rad);
  ctx.fillStyle = "rgba(32, 232, 248, 0.28)";
  ctx.beginPath();
  ctx.arc(0, 0, 5.2, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = "#34d399";
  ctx.beginPath();
  ctx.moveTo(4.2, 0);
  ctx.lineTo(-2.8, -3.0);
  ctx.lineTo(-1.4, 0);
  ctx.lineTo(-2.8, 3.0);
  ctx.closePath();
  ctx.fill();

  ctx.strokeStyle = glowColor;
  ctx.lineWidth = 0.8;
  ctx.stroke();
  ctx.restore();
}

export function createTurtleExplainer() {
  const pipePillsEl = document.getElementById("pipe-prompt-pills");
  const c0 = document.getElementById("pipe-stage-0");
  const codeBox1 = document.getElementById("pipe-stage-1");
  const c2 = document.getElementById("pipe-stage-2");
  const c3 = document.getElementById("pipe-stage-3");
  const meta0 = document.getElementById("pipe-meta-0");
  const meta1 = document.getElementById("pipe-meta-1");
  const meta2 = document.getElementById("pipe-meta-2");
  const meta3 = document.getElementById("pipe-meta-3");

  const expPresetWrap = document.getElementById("exp-preset-pills");
  const expRatioSummary = document.getElementById("exp-ratio-summary");
  const expRatioMult = document.getElementById("exp-ratio-mult");
  const expSourceTokens = document.getElementById("exp-source-tokens");
  const expStepCount = document.getElementById("exp-step-count");
  const expTimelineCanvas = document.getElementById("exp-timeline-canvas");
  const expPlayBtn = document.getElementById("exp-play-btn");
  const expRange = document.getElementById("exp-range");
  const expCanvas = document.getElementById("exp-canvas");
  const expReadout = document.getElementById("exp-readout");

  if (!pipePillsEl || !c0 || !c2 || !c3 || !expCanvas) {
    return { setModel() {}, setVisible() {} };
  }

  const st = {
    model: null,
    visible: true,
    pipeIdx: 0, // index into model.oodShowcase[0..5]
    expIdx: 2,  // default: ROCKET+FLORAL (53B -> 102 steps with REP_8 + MIRROR_X!)
    expProg: [],
    expTrace: [],
    expElemId: 4,
    expStep: 0,
    expPlaying: true,
    expAccumMs: 0,
    lastTs: 0,
    rafId: 0,
    cache: new Map(),
    pipeBtns: [],
  };

  function buildPipePills() {
    if (!st.model || !st.model.oodShowcase.length) return;
    const headline = st.model.oodShowcase.slice(0, 6);
    pipePillsEl.innerHTML = headline
      .map(
        (item, i) =>
          `<button type="button" class="seg-btn${i === st.pipeIdx ? " active" : ""}" data-pipe-idx="${i}">${SUBJECT_LABELS[item.subjId]}+${ELEMENT_LABELS[item.elemId]}</button>`
      )
      .join("");

    st.pipeBtns = Array.from(pipePillsEl.querySelectorAll("[data-pipe-idx]"));
    st.pipeBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        st.pipeIdx = Number(btn.dataset.pipeIdx);
        syncPipePills();
        renderPipeline();
      });
    });
  }

  function syncPipePills() {
    st.pipeBtns.forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.pipeIdx) === st.pipeIdx);
    });
  }

  function getCachedShowcaseData(idx) {
    if (st.cache.has(idx)) return st.cache.get(idx);
    const item = st.model.oodShowcase[idx] || st.model.oodShowcase[0];
    const session = createLlmSession(
      st.model,
      item.subjId,
      item.elemId,
      item.formId,
      item.accId,
      item.seed
    );
    while (!session.done) {
      stepLlmSession(session);
    }
    const prog = session.prog;
    const vm = executeTurtle(prog, st.model.dxQ6, st.model.dyQ6, MAX_VM_STEPS, true);
    const data = {
      item,
      prog,
      vm,
      h: session.h.map((arr) => new Int8Array(arr)),
    };
    st.cache.set(idx, data);
    return data;
  }

  function renderPipeline() {
    if (!st.model || !st.model.oodShowcase.length) return;
    const data = getCachedShowcaseData(st.pipeIdx);
    const { item } = data;
    const palHex = st.model.palettesHex[item.elemId];
    const palRgb = st.model.palettesRgb[item.elemId];

    // Stage 01: 4-Token Prompt Prefill + 3-Layer MinGRU Hidden State Heatmap
    meta0.textContent = "4 tokens · 288 B";
    const ctx0 = c0.getContext("2d");
    ctx0.fillStyle = "#080b12";
    ctx0.fillRect(0, 0, CANVAS_W, CANVAS_H);

    ctx0.fillStyle = "#f2c14e";
    ctx0.font = "bold 8px ui-monospace, monospace";
    ctx0.fillText(
      `${SUBJECT_NAMES[item.subjId]}+${ELEMENT_NAMES[item.elemId]}`,
      7,
      13
    );
    ctx0.fillStyle = "#20e8f8";
    ctx0.fillText("[OOD]", 126, 13);

    ctx0.fillStyle = "#98a2b3";
    ctx0.font = "7.5px ui-monospace, monospace";
    ctx0.fillText(
      `→ ${FORM_HUD_NAMES[item.formId]} → ${ACCENT_NAMES[item.accId]} (4-tok)`,
      7,
      24
    );

    for (let l = 0; l < 3; l++) {
      const yBase = 34 + l * 30;
      ctx0.fillStyle = "#98a2b3";
      ctx0.font = "7px ui-monospace, monospace";
      ctx0.fillText(`L${l}`, 8, yBase + 13);

      const hl = data.h[l];
      for (let i = 0; i < 96; i++) {
        const col = i % 24;
        const row = (i / 24) | 0;
        const v = hl[i] / 127;
        const rx = 24 + col * 5.2;
        const ry = yBase + row * 5.2;
        if (v >= 0) {
          const a = (0.14 + v * 0.86).toFixed(2);
          ctx0.fillStyle = `rgba(32, 232, 248, ${a})`;
        } else {
          const a = (0.14 + -v * 0.86).toFixed(2);
          ctx0.fillStyle = `rgba(242, 193, 78, ${a})`;
        }
        ctx0.fillRect(rx, ry, 4.2, 4.2);
      }
    }

    // Stage 02: Compact 56-Opcode Bytecode Program
    meta1.textContent = `${data.prog.length} bytes`;
    codeBox1.innerHTML = data.prog
      .map((op) => {
        const cat = opCategory(op);
        let cls = "";
        if (cat === "color") cls = "stage-tok-col";
        else if (cat === "loop" || cat === "mirror") cls = "stage-tok-loop";
        else if (cat === "stack") cls = "stage-tok-stack";
        else if (cat === "shape") cls = "stage-tok-shape";
        return `<span class="${cls}">${OP_HUD_NAMES[op]}</span>`;
      })
      .join("");

    // Stage 03: Q10.6 Turtle Vector Paths + x=80 Mirror Axis
    meta2.textContent = `${data.vm.vmSteps} VM steps`;
    const ctx2 = c2.getContext("2d");
    ctx2.fillStyle = "#080b12";
    ctx2.fillRect(0, 0, CANVAS_W, CANVAS_H);

    // Subtle 16px grid
    ctx2.strokeStyle = "rgba(255,255,255,0.045)";
    ctx2.lineWidth = 1;
    ctx2.beginPath();
    for (let x = 16; x < CANVAS_W; x += 16) {
      ctx2.moveTo(x + 0.5, 0);
      ctx2.lineTo(x + 0.5, CANVAS_H);
    }
    for (let y = 16; y < CANVAS_H; y += 16) {
      ctx2.moveTo(0, y + 0.5);
      ctx2.lineTo(CANVAS_W, y + 0.5);
    }
    ctx2.stroke();

    // Dashed vertical MIRROR_X axis at x=80
    ctx2.strokeStyle = "rgba(242, 193, 78, 0.35)";
    ctx2.setLineDash([3, 3]);
    ctx2.beginPath();
    ctx2.moveTo(80.5, 0);
    ctx2.lineTo(80.5, CANVAS_H);
    ctx2.stroke();
    ctx2.setLineDash([]);

    let prevX = 80;
    let prevY = 64;
    for (const step of data.vm.trace) {
      const op = step.op;
      if (op <= 4) {
        ctx2.strokeStyle = "#20e8f8";
        ctx2.lineWidth = 1.2;
        ctx2.beginPath();
        ctx2.moveTo(prevX + 0.5, prevY + 0.5);
        ctx2.lineTo(step.px + 0.5, step.py + 0.5);
        ctx2.stroke();
        if (step.mirrorX) {
          ctx2.strokeStyle = "rgba(242, 193, 78, 0.65)";
          ctx2.beginPath();
          ctx2.moveTo(CANVAS_W - prevX + 0.5, prevY + 0.5);
          ctx2.lineTo(CANVAS_W - step.px + 0.5, step.py + 0.5);
          ctx2.stroke();
        }
      } else if (op <= 8) {
        ctx2.strokeStyle = "rgba(242, 193, 78, 0.35)";
        ctx2.lineWidth = 1;
        ctx2.setLineDash([2, 2]);
        ctx2.beginPath();
        ctx2.moveTo(prevX + 0.5, prevY + 0.5);
        ctx2.lineTo(step.px + 0.5, step.py + 0.5);
        ctx2.stroke();
        ctx2.setLineDash([]);
      } else if (op === 22) {
        ctx2.fillStyle = "#8b80f9";
        ctx2.beginPath();
        ctx2.arc(step.px + 0.5, step.py + 0.5, 2.3, 0, Math.PI * 2);
        ctx2.fill();
      } else if ((op >= 24 && op <= 34) || (op >= 50 && op <= 53) || op === 55) {
        ctx2.strokeStyle = palHex[8 + step.colIdx];
        ctx2.lineWidth = 1;
        ctx2.beginPath();
        ctx2.arc(step.px + 0.5, step.py + 0.5, 3.0, 0, Math.PI * 2);
        ctx2.stroke();
        if (step.mirrorX) {
          ctx2.beginPath();
          ctx2.arc(CANVAS_W - step.px + 0.5, step.py + 0.5, 3.0, 0, Math.PI * 2);
          ctx2.stroke();
        }
      }
      prevX = step.px;
      prevY = step.py;
    }

    // Home crosshair
    ctx2.strokeStyle = "rgba(52, 211, 153, 0.7)";
    ctx2.beginPath();
    ctx2.moveTo(76, 64.5);
    ctx2.lineTo(85, 64.5);
    ctx2.moveTo(80.5, 60);
    ctx2.lineTo(80.5, 69);
    ctx2.stroke();

    // Stage 04: Final Mode 3 Canvas
    meta3.textContent = `${data.vm.drawnPixels.toLocaleString()} px`;
    const ctx3 = c3.getContext("2d");
    const img3 = ctx3.createImageData(CANVAS_W, CANVAS_H);
    renderFbToImageData(data.vm.fb, palRgb, img3);
    ctx3.putImageData(img3, 0, 0);
  }

  // ---- Interactive Mirror, Branch & Loop Explorer ----
  const expPresetBtns = Array.from(expPresetWrap.querySelectorAll("[data-exp-idx]"));
  expPresetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      st.expIdx = Number(btn.dataset.expIdx);
      expPresetBtns.forEach((b) =>
        b.classList.toggle("active", Number(b.dataset.expIdx) === st.expIdx)
      );
      loadExpProgram();
    });
  });

  function loadExpProgram() {
    if (!st.model || !st.model.oodShowcase.length) return;
    const data = getCachedShowcaseData(st.expIdx);
    st.expProg = data.prog;
    st.expTrace = data.vm.trace;
    st.expElemId = data.item.elemId;
    st.expStep = Math.min(Math.round(st.expTrace.length * 0.58), st.expTrace.length);
    expRange.max = String(st.expTrace.length);
    expRange.value = String(st.expStep);

    const mirrorSteps = st.expTrace.filter((t) => t.mirrorX === 1).length;
    const ratio = (st.expTrace.length / Math.max(1, st.expProg.length)).toFixed(1);
    expRatioSummary.textContent = `${st.expProg.length} bytecode bytes → ${st.expTrace.length} executed steps`;
    expRatioMult.textContent =
      st.expTrace.length > st.expProg.length
        ? `${ratio}× loop expansion`
        : `${mirrorSteps} mirrored steps`;

    let inLoop = false;
    let inMirror = false;
    let pushDepth = 0;
    expSourceTokens.innerHTML = st.expProg
      .map((op, pc) => {
        const isRepStart = op >= 35 && op <= 38;
        const isRepEnd = op === 39;
        const isPush = op === 22;
        const isPop = op === 23;
        const isMirror = op === 54;
        if (isRepStart) inLoop = true;
        if (isPush) pushDepth++;
        if (isMirror) inMirror = !inMirror;

        const cls = ["exp-tok"];
        if (inLoop || isMirror || inMirror) cls.push("in-loop");
        else if (pushDepth > 0 || isPop) cls.push("in-branch");

        const html = `<span class="${cls.join(" ")}" data-exp-pc="${pc}">${OP_NAMES[op]}</span>`;

        if (isRepEnd) inLoop = false;
        if (isPop && pushDepth > 0) pushDepth--;
        return html;
      })
      .join("");

    renderExpFrame();
  }

  function renderExpFrame() {
    if (!st.model || st.expProg.length === 0) return;
    const stepIdx = Math.max(0, Math.min(st.expTrace.length, st.expStep));
    expRange.value = String(stepIdx);
    expStepCount.textContent = `${stepIdx} / ${st.expTrace.length}`;

    const vm = executeTurtle(st.expProg, st.model.dxQ6, st.model.dyQ6, stepIdx, false);
    const palRgb = st.model.palettesRgb[st.expElemId];

    const ctx = expCanvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    renderFbToImageData(vm.fb, palRgb, img);
    ctx.putImageData(img, 0, 0);

    if (stepIdx > 0 && stepIdx < st.expTrace.length) {
      if (vm.finalMirrorX) {
        ctx.fillStyle = "rgba(242, 193, 78, 0.32)";
        for (let gy = 0; gy < CANVAS_H; gy += 4) {
          ctx.fillRect(80, gy, 1, 2);
        }
      }
      drawTurtleMarker(ctx, vm.px, vm.py, vm.finalAng);
    }

    const activeEntry = stepIdx > 0 ? st.expTrace[stepIdx - 1] : null;
    const activePc = activeEntry ? activeEntry.pc : -1;

    const tokEls = expSourceTokens.querySelectorAll("[data-exp-pc]");
    tokEls.forEach((el) => {
      el.classList.toggle("is-pc", Number(el.dataset.expPc) === activePc);
    });

    // Unrolled timeline bar
    const tCtx = expTimelineCanvas.getContext("2d");
    const tw = expTimelineCanvas.width;
    const th = expTimelineCanvas.height;
    tCtx.fillStyle = "#090c13";
    tCtx.fillRect(0, 0, tw, th);

    const n = Math.max(1, st.expTrace.length);
    const barW = tw / n;
    for (let i = 0; i < n; i++) {
      const tr = st.expTrace[i];
      const past = i < stepIdx;
      let fill = past ? "rgba(52, 211, 153, 0.72)" : "rgba(152, 162, 179, 0.22)";
      if (tr.loopActive || tr.mirrorX) {
        fill = past ? "rgba(242, 193, 78, 0.9)" : "rgba(242, 193, 78, 0.28)";
      } else if (tr.stack.length > 0) {
        fill = past ? "rgba(139, 128, 249, 0.88)" : "rgba(139, 128, 249, 0.28)";
      }
      const h = tr.drew ? th - 8 : th * 0.45;
      tCtx.fillStyle = fill;
      tCtx.fillRect(i * barW, th - h - 2, Math.max(1, barW - 0.6), h);
    }
    const headX = (stepIdx / n) * tw;
    tCtx.fillStyle = "#20e8f8";
    tCtx.fillRect(Math.max(0, headX - 1), 0, 2, th);

    if (activeEntry) {
      const mirTxt = activeEntry.mirrorX ? "ON" : "OFF";
      expReadout.innerHTML = `
        <span>PC: <strong class="cyan">#${String(activeEntry.pc).padStart(2, "0")}</strong></span>
        <span>Op: <strong>${OP_NAMES[activeEntry.op]}</strong></span>
        <span>Mirror: <strong class="${activeEntry.mirrorX ? "gold" : ""}">${mirTxt}</strong></span>
        <span>Stack: <strong>${activeEntry.stack.length} / 4</strong></span>
      `;
    } else {
      expReadout.innerHTML = `
        <span>PC: <strong class="cyan">#00</strong></span>
        <span>Op: <strong>Ready</strong></span>
        <span>Mirror: <strong>OFF</strong></span>
        <span>Stack: <strong>0 / 4</strong></span>
      `;
    }
  }

  function setExpPlaying(on) {
    st.expPlaying = Boolean(on);
    expPlayBtn.classList.toggle("active", st.expPlaying);
    expPlayBtn.setAttribute("aria-pressed", String(st.expPlaying));
    expPlayBtn.textContent = st.expPlaying ? "❚❚ Pause" : "▶ Play";
  }

  expPlayBtn.addEventListener("click", () => setExpPlaying(!st.expPlaying));
  expRange.addEventListener("input", () => {
    setExpPlaying(false);
    st.expStep = Number(expRange.value);
    renderExpFrame();
  });

  function tick(ts) {
    st.rafId = 0;
    if (!st.visible) return;
    const dt = st.lastTs ? Math.min(100, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.expPlaying && st.expTrace.length > 0) {
      st.expAccumMs += dt;
      const stepDelay = st.expStep >= st.expTrace.length ? 900 : 80;
      if (st.expAccumMs >= stepDelay) {
        st.expAccumMs = 0;
        st.expStep = st.expStep >= st.expTrace.length ? 0 : st.expStep + 1;
        renderExpFrame();
      }
    }
    st.rafId = requestAnimationFrame(tick);
  }

  return {
    setModel(model) {
      st.model = model;
      st.cache.clear();
      buildPipePills();
      renderPipeline();
      loadExpProgram();
      if (st.visible && !st.rafId) {
        st.lastTs = 0;
        st.rafId = requestAnimationFrame(tick);
      }
    },
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (st.visible && st.model && !st.rafId) {
        st.lastTs = 0;
        st.rafId = requestAnimationFrame(tick);
      } else if (!st.visible && st.rafId) {
        cancelAnimationFrame(st.rafId);
        st.rafId = 0;
      }
    },
  };
}
