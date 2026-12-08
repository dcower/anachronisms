/**
 * Visual Pipeline & Interactive Zero-VM GSU-2 Register Stepper
 *
 * Drives the Visual Pipeline tab:
 *   1. Live 4-Stage Self-Modifying JIT Pipeline
 *      (Prompt Token -> MinGRU Top-8 -> Cart SRAM $70:0130 Raw Bytes -> PBR=$70 Native Silicon)
 *   2. Interactive Zero-VM Register Stepper
 *      (step instruction-by-instruction with live 80x64 field + clickable pixel probe + full R0–R14 register bank)
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  VIBE_NAMES,
  VIBE_META,
  JIT_OPS,
  OP_NAMES,
  M_OUT,
  HALT_TOK,
  initLfsr,
  renderJitFrame,
  blitRaw160,
  traceGsu2Pixel,
  fmtHex4,
} from "./jit_engine.js";

const REG_ROLES = [
  { r: 0,  name: "R0",  role: "Acc / Out", rw: true },
  { r: 1,  name: "R1",  role: "x (RO)",    rw: false },
  { r: 2,  name: "R2",  role: "y (RO)",    rw: false },
  { r: 3,  name: "R3",  role: "t (RO)",    rw: false },
  { r: 4,  name: "R4",  role: "cx (RO)",   rw: false },
  { r: 5,  name: "R5",  role: "cy (RO)",   rw: false },
  { r: 6,  name: "R6",  role: "Epilogue",  rw: false },
  { r: 7,  name: "R7",  role: "Temp A",    rw: true },
  { r: 8,  name: "R8",  role: "Temp B",    rw: true },
  { r: 9,  name: "R9",  role: "SIN base",  rw: false },
  { r: 10, name: "R10", role: "COS base",  rw: false },
  { r: 11, name: "R11", role: "px (RO)",   rw: false },
  { r: 12, name: "R12", role: "LOOP cnt",  rw: false },
  { r: 13, name: "R13", role: "LOOP dst",  rw: false },
  { r: 14, name: "R14", role: "ROM ptr",   rw: true },
];

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function createVisualExplainer({ onSelectVibe, onProbeChange } = {}) {
  const dom = {
    vibePills: document.getElementById("pipe-vibe-pills"),
    meta0: document.getElementById("pipe-meta-0"),
    meta1: document.getElementById("pipe-meta-1"),
    meta2: document.getElementById("pipe-meta-2"),
    meta3: document.getElementById("pipe-meta-3"),
    vibeBox: document.getElementById("pipe-vibe-box"),
    llmCanvas: document.getElementById("pipe-stage-llm"),
    sramBox: document.getElementById("pipe-sram-box"),
    shaderCanvas: document.getElementById("pipe-stage-shader"),

    stepPrev: document.getElementById("jit-step-prev"),
    stepPlay: document.getElementById("jit-step-play"),
    stepNext: document.getElementById("jit-step-next"),
    tokenStrip: document.getElementById("jit-token-strip"),
    fieldFrame: document.getElementById("jit-field-frame"),
    stepCanvas: document.getElementById("jit-step-canvas"),
    probeCoord: document.getElementById("jit-probe-coord"),
    opName: document.getElementById("jit-op-name"),
    opAddr: document.getElementById("jit-op-addr"),
    opAsm: document.getElementById("jit-op-asm"),
    opDesc: document.getElementById("jit-op-desc"),
    opHex: document.getElementById("jit-op-hex"),
    regBank: document.getElementById("jit-reg-bank"),
    probeGrid: document.getElementById("jit-probe-grid"),
  };

  if (!dom.stepCanvas || !dom.shaderCanvas) {
    return {
      setModel() {},
      setShader() {},
      setTime() {},
      setVisible() {},
      selectStep() {},
      setProbe() {},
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
    disasm: null,
    stepDetails: [],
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

    const stops = [];
    for (let i = 0; i <= 11; i++) {
      const idx = 4 + Math.round((i / 11) * 251);
      stops.push(`${palHex[idx]} ${Math.round((i / 11) * 100)}%`);
    }

    dom.meta0.textContent = `Token #${M_OUT + st.vibeId}`;
    dom.vibeBox.innerHTML = `
      <div class="stage-prompt-tok">&lt;${vibeName}&gt;</div>
      <div class="stage-vibe-rows">
        <div class="stage-vibe-row"><span>Seed</span><strong>#${String(st.seed).padStart(4, "0")}</strong></div>
        <div class="stage-vibe-row"><span>LFSR Init</span><strong>$${fmtHex4(lfsr)}</strong></div>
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
    if (detail && (detail.outTok === HALT_TOK || detail.forcedHalt) && st.stepDetails.length > 2) {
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
    const barX = 64;
    const maxBarW = w - 102;

    detail.top8.forEach((cand, idx) => {
      const y = y0 + idx * rowH;
      const isWinner = cand.tok === detail.outTok;
      const barW = Math.max(2, Math.round(cand.prob * maxBarW));

      ctx.fillStyle = isWinner ? "#f2c14e" : "#cbd5e1";
      ctx.font = isWinner ? "bold 9.5px ui-monospace, monospace" : "9.5px ui-monospace, monospace";
      ctx.fillText(cand.hudMnem || cand.name, 8, y + 12);

      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.fillRect(barX, y + 3, maxBarW, 11);

      ctx.fillStyle = isWinner ? "#f2c14e" : "#6366f1";
      ctx.fillRect(barX, y + 3, barW, 11);

      ctx.fillStyle = isWinner ? "#f2c14e" : "#98a2b3";
      ctx.font = "9px ui-monospace, monospace";
      ctx.fillText(`${Math.round(cand.prob * 100)}%`, barX + maxBarW + 5, y + 12);
    });
  }

  function renderStage2Sram() {
    if (!dom.sramBox || !st.disasm) return;
    dom.meta2.textContent = `${st.disasm.bodyBytesLen} B emitted`;

    const rows = st.disasm.items.slice(0, 9).map((it) => `
      <div class="sram-mini-row${it.isEpilogue ? " is-epi" : ""}">
        <span class="sram-mini-addr">${fmtHex4(it.addr)}</span>
        <span class="sram-mini-hex">${escHtml(it.hexStr)}</span>
        <span class="sram-mini-asm">${escHtml(it.hudMnem)}</span>
      </div>
    `);
    if (st.disasm.items.length > 9) {
      rows.push(`
        <div class="sram-mini-row is-epi">
          <span class="sram-mini-addr">…</span>
          <span class="sram-mini-hex">+${st.disasm.items.length - 9} ops</span>
          <span class="sram-mini-asm">PLOT/STOP</span>
        </div>
      `);
    }
    dom.sramBox.innerHTML = rows.join("");
  }

  function renderStage3Shader() {
    if (!st.model || st.prog.length === 0) return;
    renderJitFrame(st.prog, st.time, st.model, shaderFb, -1);
    blitRaw160(shaderFb, st.model.palettesRgba[st.vibeId], shaderRgba);
    shaderCtx.putImageData(shaderImg, 0, 0);
    dom.meta3.textContent = `PBR=$70 · T=${st.time}`;
  }

  function renderTokenStrip() {
    if (!dom.tokenStrip || !st.disasm) return;
    dom.tokenStrip.innerHTML = "";
    st.disasm.items.forEach((it, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "vm-tok-btn" + (idx < st.activeStep ? " done" : "") + (idx === st.activeStep ? " active" : "");
      btn.textContent = `${idx + 1}:${it.hudMnem}`;
      btn.title = `$70:${fmtHex4(it.addr)} ${it.hexStr} — ${it.gsuAsm}`;
      btn.addEventListener("click", () => {
        setPlaying(false);
        selectStep(idx);
      });
      dom.tokenStrip.appendChild(btn);
    });
  }

  function renderStepperVisual() {
    if (!st.model || !st.disasm || st.disasm.items.length === 0) return;
    const idx = Math.max(0, Math.min(st.disasm.items.length - 1, st.activeStep));
    st.activeStep = idx;
    const item = st.disasm.items[idx];

    // 1. Render intermediate 80x64 field up to instruction idx
    renderJitFrame(st.prog, st.time, st.model, stepFb, idx);
    blitRaw160(stepFb, st.model.palettesRgba[st.vibeId], stepRgba);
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

    // 2. Trace exact hardware registers R0..R14 for probed pixel
    const trace = traceGsu2Pixel(st.prog, st.probeX, st.probeY, st.time, st.model);
    const snap = trace.steps[idx] || trace.steps[trace.steps.length - 1];
    const colorIdx = snap.colorIdx;
    const colorHex = st.model.palettesHex[st.vibeId][colorIdx];
    const changedSet = new Set(snap.changed);

    // 3. Update token strip & instruction banner
    const btns = dom.tokenStrip.querySelectorAll(".vm-tok-btn");
    btns.forEach((b, i) => {
      b.classList.toggle("done", i < idx);
      b.classList.toggle("active", i === idx);
    });

    dom.opName.textContent = `#${idx + 1} · ${item.name}`;
    dom.opAddr.textContent = `$70:${fmtHex4(item.addr)} (${item.isEpilogue ? "87 B fixed" : `${item.bytes.length} B raw`})`;
    dom.opAsm.textContent = item.gsuAsm;
    dom.opDesc.textContent = item.desc;
    dom.opHex.textContent = item.isEpilogue ? "EPILOGUE" : `HEX: ${item.hexStr}`;
    dom.probeCoord.innerHTML = `Probe <strong>(${st.probeX}, ${st.probeY})</strong> · T=${st.time}`;

    // 4. Render all 15 SuperFX registers R0..R14
    dom.regBank.innerHTML = REG_ROLES.map(({ r, name, role, rw }) => {
      const val = snap.regsAfter[r];
      const disp = (r === 9 || r === 10 || r === 13 || r === 14) ? `$${fmtHex4(val)}` : String(val);
      const chg = changedSet.has(r);
      return `
        <div class="jit-reg-slot${rw ? " is-rw" : ""}${chg ? " is-changed" : ""}">
          <span class="jit-reg-k">${name}</span>
          <span class="jit-reg-v">${disp}</span>
          <span class="jit-reg-role">${role}</span>
        </div>
      `;
    }).join("");

    // 5. Probed pixel inputs, ROM fetch & output color
    const px = st.probeY * VM_W + st.probeX;
    const romInfo = snap.romFetchAddr >= 0
      ? `$41:${fmtHex4(snap.romFetchAddr)} → ${snap.romFetchVal}`
      : "None (pure reg ALU)";
    dom.probeGrid.innerHTML = `
      <div class="vm-probe-cell"><span class="vm-probe-k">XY / Polar LUTs</span><span class="vm-probe-v">${st.probeX},${st.probeY} · R=${st.model.radLut[px]} A=${st.model.angLut[px]}</span></div>
      <div class="vm-probe-cell"><span class="vm-probe-k">Bank $41 R14 Fetch</span><span class="vm-probe-v">${romInfo}</span></div>
      <div class="vm-probe-cell"><span class="vm-probe-k">Mode 3 Output</span><span class="vm-probe-v"><span class="probe-swatch" style="background:${colorHex}"></span>#${colorIdx} (${colorHex})</span></div>
    `;

    renderStage1Llm();
  }

  function selectStep(idx) {
    if (!st.disasm || st.disasm.items.length === 0) return;
    const len = st.disasm.items.length;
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
        if (!st.visible || !st.disasm || st.disasm.items.length === 0) return;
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
    if (onProbeChange) onProbeChange(st.probeX, st.probeY);
  }

  dom.stepPrev?.addEventListener("click", () => { setPlaying(false); selectStep(st.activeStep - 1); });
  dom.stepNext?.addEventListener("click", () => { setPlaying(false); selectStep(st.activeStep + 1); });
  dom.stepPlay?.addEventListener("click", () => setPlaying(!st.playing));

  // ── 40-Token -> Raw SuperFX GSU-2 Silicon Macro Table ───────────────────
  const macroFiltersEl = document.getElementById("jit-macro-filters");
  const macroGridEl = document.getElementById("jit-macro-grid");
  const macroDetailEl = document.getElementById("jit-macro-detail");
  const macroUsedSummaryEl = document.getElementById("jit-macro-used-summary");

  let macroFilter = "all";
  let selectedMacroId = 35; // SIN (5-byte ROM LUT macro) as engaging default

  function macroGroupOf(op) {
    if (op.cat === "load" || op.cat === "temp") return "move";
    if (op.cat === "lut" || op.cat === "trig") return "lut";
    if (op.cat === "alu" || op.cat === "shift") return "alu";
    return "halt";
  }

  function macroGroupLabel(op) {
    if (op.cat === "load") return "Move · Input";
    if (op.cat === "temp") return "Move · Scratch";
    if (op.cat === "lut") return "ROM LUT · Polar";
    if (op.cat === "trig") return "ROM LUT · Trig";
    if (op.cat === "shift") return "ALU · Shift/Mul";
    if (op.cat === "halt") return "Control · Halt";
    return "ALU";
  }

  function getActiveUsageCounts() {
    const counts = new Uint16Array(JIT_OPS.length);
    for (let i = 0; i < st.prog.length; i++) {
      const id = st.prog[i];
      if (id >= 0 && id < counts.length) counts[id]++;
    }
    return counts;
  }

  function renderMacroDetail(usageCounts) {
    if (!macroDetailEl) return;
    const op = JIT_OPS[selectedMacroId] || JIT_OPS[0];
    const hexBytes = op.bytes.length
      ? op.bytes.map((b) => b.toString(16).toUpperCase().padStart(2, "0")).join(" ")
      : "(Appends 87 B epilogue)";
    const usedCnt = usageCounts[op.id] || 0;
    const byteLenText = op.bytes.length ? `${op.bytes.length} byte${op.bytes.length === 1 ? "" : "s"}` : "0 body bytes";
    const writesReg = op.id === 8 ? "R7 (Temp A)"
      : op.id === 9 ? "R8 (Temp B)"
      : op.id === 39 ? "None (hand-off to epilogue)"
      : (op.cat === "lut" || op.cat === "trig") ? "R0 (acc) + R14 (ROM addr)"
      : "R0 (accumulator)";

    macroDetailEl.innerHTML = `
      <div class="jmd-head">
        <div>
          <span class="jmd-id mono">#${String(op.id).padStart(2, "0")}</span>
          <strong class="jmd-name mono">${escHtml(op.name)}</strong>
        </div>
        <span class="jmd-cat mono">${escHtml(macroGroupLabel(op))}</span>
      </div>
      <div class="jmd-row">
        <span class="jmd-k">Raw GSU-2 Bytes (${escHtml(byteLenText)})</span>
        <code class="jmd-bytes">${escHtml(hexBytes)}</code>
      </div>
      <div class="jmd-row">
        <span class="jmd-k">SuperFX GSU-2 Mnemonics</span>
        <code class="jmd-asm">${escHtml(op.gsuAsm)}</code>
      </div>
      <div class="jmd-row">
        <span class="jmd-k">Register Effect</span>
        <p class="jmd-desc">${escHtml(op.desc)}<br/><span class="mono" style="font-size:0.72rem;opacity:0.85;">Writes: ${escHtml(writesReg)}</span></p>
      </div>
      <div class="jmd-row">
        <span class="jmd-k">Active Shader Status</span>
        <div class="jmd-usage mono${usedCnt > 0 ? " is-used" : ""}">
          ${usedCnt > 0 ? `Emitted ${usedCnt}× in current live shader` : "Not emitted in current live shader"}
        </div>
      </div>
      <div class="jmd-safety">
        <div class="jmd-k">Safety-by-Construction Invariants</div>
        <div class="jmd-inv-list">
          <span>0 branches (R15 untouched)</span>
          <span>0 Cart SRAM writes</span>
          <span>Loop &amp; LUT regs (R1&ndash;R6, R9&ndash;R13) protected</span>
        </div>
      </div>
    `;
  }

  function renderMacroTable() {
    if (!macroGridEl) return;
    const usageCounts = getActiveUsageCounts();
    let uniqueUsed = 0;
    for (let i = 0; i < usageCounts.length; i++) {
      if (usageCounts[i] > 0) uniqueUsed++;
    }
    if (macroUsedSummaryEl) {
      macroUsedSummaryEl.textContent = `${uniqueUsed} / 40 tokens used in active shader`;
    }

    const items = JIT_OPS.filter((op) => {
      if (macroFilter === "all") return true;
      if (macroFilter === "used") return usageCounts[op.id] > 0;
      return macroGroupOf(op) === macroFilter;
    });

    if (!items.length) {
      macroGridEl.innerHTML = `<div class="jit-macro-empty mono">No tokens match this filter.</div>`;
      renderMacroDetail(usageCounts);
      return;
    }

    macroGridEl.innerHTML = items.map((op) => {
      const cnt = usageCounts[op.id];
      const grp = macroGroupOf(op);
      const isSel = op.id === selectedMacroId;
      const hexPreview = op.bytes.length
        ? op.bytes.map((b) => b.toString(16).toUpperCase().padStart(2, "0")).join(" ")
        : "EPILOGUE";
      return `
        <button type="button" class="jit-mcell is-${grp}${cnt > 0 ? " is-used" : ""}${isSel ? " is-selected" : ""}"
                data-macro-id="${op.id}">
          <div class="jit-mcell-top">
            <span class="jit-mid">#${String(op.id).padStart(2, "0")}</span>
            <span class="jit-mname">${escHtml(op.name)}</span>
            ${cnt > 0 ? `<span class="jit-mcnt">&times;${cnt}</span>` : `<span class="jit-mlen">${op.bytes.length}B</span>`}
          </div>
          <div class="jit-mhex">${escHtml(hexPreview)}</div>
        </button>
      `;
    }).join("");

    renderMacroDetail(usageCounts);
  }

  macroFiltersEl?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-macro-filter]");
    if (!btn) return;
    macroFilter = btn.dataset.macroFilter || "all";
    macroFiltersEl.querySelectorAll("[data-macro-filter]").forEach((b) => {
      b.classList.toggle("is-active", b === btn);
    });
    renderMacroTable();
  });

  macroGridEl?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-macro-id]");
    if (!btn) return;
    selectedMacroId = Number(btn.dataset.macroId);
    renderMacroTable();
  });

  renderMacroTable();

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
    setShader({ vibeId, seed, prog, disasm, stepDetails, time }) {
      st.vibeId = vibeId;
      st.seed = seed;
      st.prog = prog ? prog.slice() : [];
      st.disasm = disasm;
      st.stepDetails = stepDetails || [];
      st.time = time ?? st.time;
      st.activeStep = Math.max(0, (disasm?.items.length || 1) - 1);
      syncVibePills();
      renderStage0Prompt();
      renderStage2Sram();
      renderTokenStrip();
      renderMacroTable();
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
    setProbe(x, y) {
      st.probeX = x;
      st.probeY = y;
      if (st.visible && st.model && st.prog.length > 0) renderStepperVisual();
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
