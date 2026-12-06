/**
 * Visual Pipeline & Interactive Art Forge Stepper for SNES SuperFX AI Game Mixer.
 */

import {
  GAME_NAMES,
  GAME_LABELS,
  GAME_C_LABELS,
  TWIST_NAMES,
  SLOT_NAMES,
  OP_NAMES,
  OP_ART_DONE,
  bgr555ToHex,
  opCategory,
  createLlmSession,
  stepLlmSession,
  compileAndForge,
  stampPartOntoCanvas,
  applyAutoOutline,
  fusePalettes,
  MixerSim,
  smartBotPad,
  buildSpriteOffscreens,
  renderMixerFrame,
} from "./gmix.js";

const HEADLINE_SHOWCASE_INDICES = [0, 1, 2, 4]; // FLAPPY+SPACE, FLAPPY+SPACE+BRICK, SNAKE+FROGGER, BRICK+SPACE

export function createMixerExplainer() {
  const pipePillsEl = document.getElementById("pipe-mashup-pills");
  const c0 = document.getElementById("pipe-stage-0");
  const codeBox1 = document.getElementById("pipe-stage-1");
  const c2 = document.getElementById("pipe-stage-2");
  const c3 = document.getElementById("pipe-stage-3");
  const meta0 = document.getElementById("pipe-meta-0");
  const meta1 = document.getElementById("pipe-meta-1");
  const meta2 = document.getElementById("pipe-meta-2");
  const meta3 = document.getElementById("pipe-meta-3");

  const forgeCanvas = document.getElementById("forge-step-canvas");
  const forgeRange = document.getElementById("forge-range");
  const forgePlayBtn = document.getElementById("forge-play-btn");
  const forgeCaption = document.getElementById("forge-step-caption");
  const stepperBadge = document.getElementById("stepper-badge");

  if (!pipePillsEl || !c0 || !c2 || !c3 || !forgeCanvas) {
    return { setModel() {}, setActiveMashup() {}, setVisible() {} };
  }

  const offscreen256 = document.createElement("canvas");
  offscreen256.width = 256;
  offscreen256.height = 224;
  const offCtx = offscreen256.getContext("2d");

  const st = {
    model: null,
    visible: true,
    pipeIdx: 0,
    pipeCache: new Map(),
    pipeSim: null,
    pipeSprites: null,
    pipeEntry: null,
    pipeBtns: [],
    // Art Forge Stepper state
    forgeSteps: [],
    forgeIdx: 0,
    forgePlaying: true,
    forgeAccumMs: 0,
    simAccumMs: 0,
    lastTs: 0,
    rafId: 0,
  };

  function getShowcaseEntry(showIdx) {
    if (st.pipeCache.has(showIdx)) return st.pipeCache.get(showIdx);
    const item = st.model.oodShowcase[showIdx] || st.model.oodShowcase[0];
    const seed = showIdx + 1;
    const sess = createLlmSession(st.model, item.gameA, item.gameB, item.gameC, item.twist, seed);
    const hPrefill = sess.h.map((a) => new Int8Array(a));
    while (!sess.done) stepLlmSession(sess);
    const forged = compileAndForge(sess.prog, st.model, { applyDefaults: true });
    const entry = {
      item,
      seed,
      pidx: sess.pidx,
      prog: sess.prog.slice(),
      hPrefill,
      forged,
    };
    st.pipeCache.set(showIdx, entry);
    return entry;
  }

  function buildPipePills() {
    const items = HEADLINE_SHOWCASE_INDICES.map((idx) => ({
      idx,
      item: st.model.oodShowcase[idx] || st.model.oodShowcase[0],
    }));
    pipePillsEl.innerHTML = items
      .map(({ idx, item }, i) => {
        let lbl = `${GAME_LABELS[item.gameA]}+${GAME_LABELS[item.gameB]}`;
        if (item.gameC > 0) lbl += `+${GAME_C_LABELS[item.gameC]}`;
        return `<button type="button" class="seg-btn${i === st.pipeIdx ? " active" : ""}" data-pipe-slot="${i}" data-show-idx="${idx}">${lbl}</button>`;
      })
      .join("");
    st.pipeBtns = Array.from(pipePillsEl.querySelectorAll("[data-pipe-slot]"));
    st.pipeBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        st.pipeIdx = Number(btn.dataset.pipeSlot);
        st.pipeBtns.forEach((b) => b.classList.toggle("active", Number(b.dataset.pipeSlot) === st.pipeIdx));
        renderPipeline(Number(btn.dataset.showIdx));
      });
    });
  }

  function renderPipeline(showIdx) {
    const entry = getShowcaseEntry(showIdx);
    st.pipeEntry = entry;
    const { item, prog, hPrefill, forged } = entry;

    // Stage 01: 4-Slot Prompt -> 3-Layer MinGRU Hidden State Heatmap
    meta0.textContent = "3-tok prefill · 288 B";
    const ctx0 = c0.getContext("2d");
    ctx0.fillStyle = "#080b12";
    ctx0.fillRect(0, 0, 160, 128);

    ctx0.fillStyle = "#f2c14e";
    ctx0.font = "bold 7.5px ui-monospace, monospace";
    let label = `${GAME_NAMES[item.gameA]}+${GAME_NAMES[item.gameB]}`;
    if (item.gameC > 0) label += `+${GAME_NAMES[item.gameC - 1]}`;
    ctx0.fillText(label.slice(0, 18), 6, 12);
    ctx0.fillStyle = "#20e8f8";
    ctx0.fillText("[OOD]", 126, 12);
    ctx0.fillStyle = "#94a3b8";
    ctx0.font = "7px ui-monospace, monospace";
    ctx0.fillText(`TWIST: ${TWIST_NAMES[item.twist]} · 3×96 int8`, 6, 23);

    for (let l = 0; l < 3; l++) {
      const yBase = 32 + l * 31;
      ctx0.fillStyle = "#94a3b8";
      ctx0.font = "7px ui-monospace, monospace";
      ctx0.fillText(`L${l}`, 6, yBase + 13);
      const hl = hPrefill[l];
      for (let i = 0; i < 96; i++) {
        const col = i % 32;
        const row = (i / 32) | 0;
        const v = hl[i] / 127;
        const x = 22 + col * 4;
        const y = yBase + row * 7;
        if (v >= 0) {
          ctx0.fillStyle = `rgba(32, 232, 248, ${(0.14 + v * 0.86).toFixed(2)})`;
        } else {
          ctx0.fillStyle = `rgba(242, 193, 78, ${(0.14 + -v * 0.86).toFixed(2)})`;
        }
        ctx0.fillRect(x, y, 3, 5);
      }
    }

    // Stage 02: Syntax-Colored Unified Bytecode
    meta1.textContent = `${prog.length} bytes`;
    const artIdx = prog.indexOf(OP_ART_DONE);
    codeBox1.innerHTML = prog
      .map((op, i) => {
        const cat = opCategory(op);
        const color =
          op === OP_ART_DONE || op === 102
            ? "#f2c14e"
            : i < artIdx
              ? cat === "pal"
                ? "#f59e0b"
                : cat === "forge"
                  ? "#20e8f8"
                  : "#cbd5e1"
              : cat === "tool" || cat === "score"
                ? "#34d399"
                : cat === "world"
                  ? "#f2c14e"
                  : cat === "enemy"
                    ? "#fb7185"
                    : "#93c5fd";
        return `<span style="color:${color}">${OP_NAMES[op]}</span>`;
      })
      .join(" ");

    // Stage 03: Forged 4bpp Sprites + Fused Palette
    meta2.textContent = "4 × 16×16 · 512 B";
    const ctx2 = c2.getContext("2d");
    ctx2.imageSmoothingEnabled = false;
    ctx2.fillStyle = "#080b12";
    ctx2.fillRect(0, 0, 160, 128);

    const sprites = buildSpriteOffscreens(forged.canvases, forged.objPal);
    st.pipeSprites = sprites;

    for (let s = 0; s < 4; s++) {
      const bx = 6 + s * 38;
      const by = 14;
      ctx2.fillStyle = "#121828";
      ctx2.fillRect(bx, by, 34, 34);
      ctx2.strokeStyle = s === 0 ? "#f2c14e" : "#2c3854";
      ctx2.strokeRect(bx + 0.5, by + 0.5, 33, 33);
      ctx2.drawImage(sprites[s], bx + 1, by + 1, 32, 32);
      ctx2.fillStyle = "#94a3b8";
      ctx2.font = "6.5px ui-monospace, monospace";
      ctx2.fillText(SLOT_NAMES[s], bx + 3, by + 44);
    }

    // Fused 16-color OBJ palette strip
    ctx2.fillStyle = "#94a3b8";
    ctx2.font = "7px ui-monospace, monospace";
    ctx2.fillText(`FUSED PALETTE (${GAME_NAMES[forged.cfg.palA]}×${GAME_NAMES[forged.cfg.palB]})`, 6, 76);
    for (let i = 0; i < 16; i++) {
      const sx = 6 + i * 9.2;
      ctx2.fillStyle = i === 0 ? "#182032" : bgr555ToHex(forged.objPal[i]);
      ctx2.fillRect(Math.round(sx), 82, 8, 16);
    }
    ctx2.fillStyle = "#64748b";
    ctx2.font = "6.5px ui-monospace, monospace";
    ctx2.fillText("INK  RAMP-A  RAMP-B  BLEND  HOT", 6, 110);
    ctx2.fillStyle = "#34d399";
    ctx2.fillText("DMA $70:0600 -> OBJ VRAM $4000", 6, 121);

    // Stage 04: Reset live mini Engine B sim
    meta3.textContent = "60 FPS Mode 1";
    st.pipeSim = new MixerSim(forged.cfg, entry.pidx, entry.seed, st.model.sinLut);
    for (let f = 0; f < 30; f++) {
      st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
    }
    drawStage4Frame();
  }

  function drawStage4Frame() {
    if (!st.pipeSim || !st.pipeEntry || !st.pipeSprites) return;
    const { item, forged } = st.pipeEntry;
    renderMixerFrame(offCtx, {
      sim: st.pipeSim,
      sprites: st.pipeSprites,
      bgPal: forged.bgPal,
      objPal: forged.objPal,
      gameA: item.gameA,
      gameB: item.gameB,
      gameC: item.gameC,
      twist: item.twist,
      isOod: true,
      forging: false,
      forgeProgress: 42,
      forgeTotal: 42,
      lastTokName: "",
      paused: false,
      autoBot: true,
      showHud: true,
    });
    const ctx3 = c3.getContext("2d");
    ctx3.imageSmoothingEnabled = false;
    ctx3.drawImage(offscreen256, 0, 0, 256, 224, 0, 0, 160, 128);
  }

  // ---- Interactive Art Forge Layer Stepper ----
  function buildForgeSteps(prog) {
    if (!st.model) return;
    const steps = [];
    const canvases = [
      new Uint8Array(256),
      new Uint8Array(256),
      new Uint8Array(256),
      new Uint8Array(256),
    ];
    let palA = 0;
    let palB = 1;
    let curSlot = 0;
    let curRamp = 0;

    const snap = (caption, activeSlot, phase) => {
      const { objPal } = fusePalettes(palA, palB, st.model.bgRamps, st.model.objRamps);
      steps.push({
        caption,
        activeSlot,
        phase,
        objPal,
        canvases: canvases.map((c) => new Uint8Array(c)),
      });
    };

    for (let i = 0; i < prog.length; i++) {
      const op = prog[i];
      if (op === OP_ART_DONE || op === 102) break;
      if (op <= 5) {
        palA = op;
      } else if (op <= 11) {
        palB = op - 6;
        snap(`Palette fused: ${GAME_NAMES[palA]} (Ramp A) × ${GAME_NAMES[palB]} (Ramp B)`, -1, "pal");
      } else if (op <= 15) {
        curSlot = op - 12;
      } else if (op <= 19) {
        curRamp = op - 16;
      } else if (op <= 55) {
        stampPartOntoCanvas(canvases[curSlot], st.model.artParts[op - 20], curRamp);
        const rampName = ["RAMP_A", "RAMP_B", "RAMP_BLEND", "RAMP_HOT"][curRamp];
        snap(`Stamp ${OP_NAMES[op]} → ${SLOT_NAMES[curSlot]} (${rampName})`, curSlot, "stamp");
      }
    }

    // Apply safety defaults if any slot empty, then auto-outline step
    const defaults = [0, 12, 20, 26];
    for (let s = 0; s < 4; s++) {
      if (!canvases[s].some((v) => v !== 0)) {
        stampPartOntoCanvas(canvases[s], st.model.artParts[defaults[s]], s & 3);
      }
      applyAutoOutline(canvases[s]);
    }
    snap("Single-pass 4-neighbor ink outline (value >= 2 -> color 1) + 4bpp OBJ pack (512 B)", -1, "outline");

    st.forgeSteps = steps;
    st.forgeIdx = steps.length - 1;
    forgeRange.max = String(Math.max(0, steps.length - 1));
    forgeRange.value = String(st.forgeIdx);
    drawForgeStep();
  }

  function drawForgeStep() {
    if (!st.forgeSteps.length) return;
    const step = st.forgeSteps[st.forgeIdx];
    stepperBadge.textContent = `Step ${st.forgeIdx + 1} / ${st.forgeSteps.length}`;
    forgeCaption.textContent = step.caption;
    forgeRange.value = String(st.forgeIdx);

    const ctx = forgeCanvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, 288, 112);

    const hexPal = Array.from(step.objPal, (c) => bgr555ToHex(c));
    for (let s = 0; s < 4; s++) {
      const bx = 8 + s * 70;
      const by = 10;
      const isHot = step.activeSlot === s || step.phase === "outline";
      ctx.fillStyle = "#111624";
      ctx.fillRect(bx, by, 62, 62);
      ctx.strokeStyle = isHot ? "#f2c14e" : "#27324b";
      ctx.lineWidth = isHot ? 1.5 : 1;
      ctx.strokeRect(bx + 0.5, by + 0.5, 61, 61);

      const cv = step.canvases[s];
      for (let y = 0; y < 16; y++) {
        for (let x = 0; x < 16; x++) {
          const ci = cv[y * 16 + x] & 0x0f;
          if (ci === 0) continue;
          ctx.fillStyle = hexPal[ci];
          ctx.fillRect(bx + 7 + x * 3, by + 7 + y * 3, 3, 3);
        }
      }

      ctx.fillStyle = isHot ? "#f2c14e" : "#94a3b8";
      ctx.font = "bold 8px ui-monospace, monospace";
      ctx.fillText(SLOT_NAMES[s], bx + 14, by + 75);
    }

    // Compact fused palette bar along the bottom
    for (let i = 0; i < 16; i++) {
      ctx.fillStyle = i === 0 ? "#182032" : hexPal[i];
      ctx.fillRect(8 + i * 17, 94, 15, 11);
    }
  }

  forgePlayBtn.addEventListener("click", () => {
    st.forgePlaying = !st.forgePlaying;
    forgePlayBtn.classList.toggle("active", st.forgePlaying);
    forgePlayBtn.setAttribute("aria-pressed", st.forgePlaying ? "true" : "false");
    forgePlayBtn.innerHTML = st.forgePlaying ? "<span>❚❚ Pause</span>" : "<span>▶ Play</span>";
  });

  forgeRange.addEventListener("input", () => {
    st.forgePlaying = false;
    forgePlayBtn.classList.remove("active");
    forgePlayBtn.setAttribute("aria-pressed", "false");
    forgePlayBtn.innerHTML = "<span>▶ Play</span>";
    st.forgeIdx = Number(forgeRange.value);
    drawForgeStep();
  });

  function loop(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(80, ts - st.lastTs);
    st.lastTs = ts;

    if (st.visible && st.model) {
      // Animate Stage 04 mini gameplay at 30 FPS (lightweight & smooth)
      if (st.pipeSim) {
        st.simAccumMs += dt;
        if (st.simAccumMs >= 33) {
          st.simAccumMs -= 33;
          st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
          if (st.pipeSim.status !== 0 || st.pipeSim.frame > 360) {
            st.pipeSim.reset();
          }
          drawStage4Frame();
        }
      }

      // Animate Art Forge Stepper
      if (st.forgePlaying && st.forgeSteps.length > 1) {
        st.forgeAccumMs += dt;
        const delay = st.forgeIdx === st.forgeSteps.length - 1 ? 1800 : 750;
        if (st.forgeAccumMs >= delay) {
          st.forgeAccumMs = 0;
          st.forgeIdx = (st.forgeIdx + 1) % st.forgeSteps.length;
          drawForgeStep();
        }
      }
    }

    st.rafId = requestAnimationFrame(loop);
  }

  return {
    setModel(model) {
      st.model = model;
      buildPipePills();
      renderPipeline(HEADLINE_SHOWCASE_INDICES[0]);
      if (!st.rafId) st.rafId = requestAnimationFrame(loop);
    },
    setActiveMashup({ prog }) {
      if (!st.model || !prog) return;
      buildForgeSteps(prog);
    },
    setVisible(vis) {
      st.visible = vis;
    },
  };
}
