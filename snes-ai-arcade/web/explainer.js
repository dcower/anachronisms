/**
 * Visual Pipeline & Token-by-Token Top-8 Sampler Scrubber for SNES SuperFX AI Arcade.
 */

import {
  GENRE_META,
  GENRE_NAMES,
  OP_NAMES,
  BG_LABELS,
  PAL_LABELS,
  CTRL_LABELS,
  ACT_LABELS,
  GOAL_LABELS,
  PLAYER_SPR_NAMES,
  ENT_SPR_NAMES,
  generateProgram,
  compileGame,
  ArcadeSim,
  smartBotPad,
  opCategory,
  bgr555ToHex,
  drawEntitySpritePreview,
  renderArcadeFrame,
} from "./arcade_engine.js";

export function createArcadeExplainer() {
  const pipePillsEl = document.getElementById("pipe-genre-pills");
  const c0 = document.getElementById("pipe-stage-0");
  const codeBox1 = document.getElementById("pipe-stage-1");
  const c2 = document.getElementById("pipe-stage-2");
  const c3 = document.getElementById("pipe-stage-3");
  const meta0 = document.getElementById("pipe-meta-0");
  const meta1 = document.getElementById("pipe-meta-1");
  const meta2 = document.getElementById("pipe-meta-2");
  const meta3 = document.getElementById("pipe-meta-3");

  const tokCanvas = document.getElementById("tok-step-canvas");
  const tokRange = document.getElementById("tok-range");
  const tokPlayBtn = document.getElementById("tok-play-btn");
  const tokCaption = document.getElementById("tok-step-caption");
  const tokBadge = document.getElementById("tok-step-badge");

  if (!pipePillsEl || !c0 || !c2 || !c3 || !tokCanvas) {
    return { setModel() {}, setActiveGame() {}, setVisible() {} };
  }

  const offscreen256 = document.createElement("canvas");
  offscreen256.width = 256;
  offscreen256.height = 224;
  const offCtx = offscreen256.getContext("2d");

  const st = {
    model: null,
    visible: true,
    pipeGenre: 0,
    pipeCache: new Map(),
    pipeEntry: null,
    pipeSim: null,
    pipeBtns: [],
    // Token-by-token scrubber state
    activeGame: null,
    tokIdx: 0,
    tokPlaying: true,
    tokAccumMs: 0,
    simAccumMs: 0,
    lastTs: 0,
    rafId: 0,
  };

  function getGenreEntry(gid) {
    if (st.pipeCache.has(gid)) return st.pipeCache.get(gid);
    const seed = GENRE_META[gid].defaultSeed;
    const gen = generateProgram(st.model, gid, seed, true);
    const cfg = compileGame(gen.prog);
    const entry = {
      genreId: gid,
      seed,
      prog: gen.prog,
      trace: gen.trace,
      hFinal: gen.hFinal,
      cfg,
    };
    st.pipeCache.set(gid, entry);
    return entry;
  }

  function buildPipePills() {
    pipePillsEl.innerHTML = GENRE_META.map(
      (g, i) => `<button type="button" class="seg-btn${i === st.pipeGenre ? " active" : ""}" data-pipe-genre="${g.id}">${g.name}</button>`,
    ).join("");
    st.pipeBtns = Array.from(pipePillsEl.querySelectorAll("[data-pipe-genre]"));
    st.pipeBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        st.pipeGenre = Number(btn.dataset.pipeGenre);
        st.pipeBtns.forEach((b) => b.classList.toggle("active", Number(b.dataset.pipeGenre) === st.pipeGenre));
        renderPipeline(st.pipeGenre);
      });
    });
  }

  function renderPipeline(gid) {
    if (!st.model) return;
    const entry = getGenreEntry(gid);
    st.pipeEntry = entry;
    const { seed, prog, hFinal, cfg } = entry;

    // Stage 01: 3-Layer MinGRU Hidden State Heatmap (3x96 int8 = 288 B)
    meta0.textContent = "3×96 int8 · 288 B";
    const ctx0 = c0.getContext("2d");
    ctx0.fillStyle = "#080b12";
    ctx0.fillRect(0, 0, 160, 128);

    ctx0.fillStyle = "#f2c14e";
    ctx0.font = "bold 7.5px ui-monospace, monospace";
    ctx0.fillText(`PROMPT: <${GENRE_NAMES[gid]}>`, 6, 12);
    ctx0.fillStyle = "#20e8f8";
    ctx0.fillText(`#${seed}`, 130, 12);
    ctx0.fillStyle = "#94a3b8";
    ctx0.font = "7px ui-monospace, monospace";
    ctx0.fillText("3-LAYER 1.58B MINGRU STATE", 6, 23);

    for (let l = 0; l < 3; l++) {
      const yBase = 32 + l * 31;
      ctx0.fillStyle = "#94a3b8";
      ctx0.font = "7px ui-monospace, monospace";
      ctx0.fillText(`L${l}`, 6, yBase + 13);
      const hl = hFinal[l];
      for (let i = 0; i < 96; i++) {
        const col = i % 32;
        const row = (i / 32) | 0;
        const v = hl[i] / 127;
        const x = 22 + col * 4;
        const y = yBase + row * 7;
        ctx0.fillStyle = v >= 0
          ? `rgba(32, 232, 248, ${(0.14 + v * 0.86).toFixed(2)})`
          : `rgba(242, 193, 78, ${(0.14 + -v * 0.86).toFixed(2)})`;
        ctx0.fillRect(x, y, 3, 5);
      }
    }

    // Stage 02: Syntax-Colored Game Bytecode
    meta1.textContent = `${prog.length} bytes`;
    codeBox1.innerHTML = prog
      .map((op) => {
        const cat = opCategory(op);
        const color =
          cat === "entity" || cat === "goal"
            ? "#f2c14e"
            : cat === "scoring"
              ? "#34d399"
              : cat === "hazard"
                ? "#fb7185"
                : cat === "move"
                  ? "#20e8f8"
                  : cat === "palette"
                    ? "#f59e0b"
                    : "#a5b4fc";
        return `<span style="color:${color}">${OP_NAMES[op]}</span>`;
      })
      .join(" ");

    // Stage 03: Compiled Sprites, Rules & 15-Bit Theme Palette
    meta2.textContent = `${PAL_LABELS[cfg.pal]} · ${BG_LABELS[cfg.bg]}`;
    const ctx2 = c2.getContext("2d");
    ctx2.imageSmoothingEnabled = false;
    ctx2.fillStyle = "#080b12";
    ctx2.fillRect(0, 0, 160, 128);

    const slots = [
      { label: "HERO", spr: PLAYER_SPR_NAMES[cfg.playerSpr], cls: 0, touch: 0, gold: true },
      { label: "ENT A", spr: ENT_SPR_NAMES[cfg.ent[0].spr], cls: 0, touch: cfg.ent[0].onTouch, gold: false },
      cfg.ent[1].enabled
        ? { label: "ENT B", spr: ENT_SPR_NAMES[cfg.ent[1].spr], cls: 1, touch: cfg.ent[1].onTouch, gold: false }
        : null,
    ].filter(Boolean);

    const slotW = 44;
    const startX = Math.floor((160 - slots.length * slotW - (slots.length - 1) * 6) / 2);
    slots.forEach((s, i) => {
      const bx = startX + i * (slotW + 6);
      const by = 10;
      ctx2.fillStyle = "#121828";
      ctx2.fillRect(bx, by, slotW, 40);
      ctx2.strokeStyle = s.gold ? "#f2c14e" : "#2c3854";
      ctx2.strokeRect(bx + 0.5, by + 0.5, slotW - 1, 39);
      drawEntitySpritePreview(ctx2, s.spr, cfg.pal, s.cls, s.touch, bx + 6, by + 4, 2);
      ctx2.fillStyle = "#94a3b8";
      ctx2.font = "6.5px ui-monospace, monospace";
      ctx2.fillText(s.label, bx + 8, by + 50);
    });

    ctx2.fillStyle = "#eef2f8";
    ctx2.font = "6.8px ui-monospace, monospace";
    ctx2.fillText(`${CTRL_LABELS[cfg.ctrl].toUpperCase()} · ${ACT_LABELS[cfg.act].toUpperCase()}`, 8, 76);
    ctx2.fillStyle = "#34d399";
    ctx2.fillText(`GOAL: ${GOAL_LABELS[cfg.goal].toUpperCase()} · ${cfg.hpMax} HP`, 8, 88);

    const rawPal = st.model.palettes[cfg.pal];
    const palIdxs = [0, 2, 5, 7, 17, 18, 19, 21, 22, 25, 26, 29];
    for (let i = 0; i < palIdxs.length; i++) {
      ctx2.fillStyle = bgr555ToHex(rawPal[palIdxs[i]]);
      ctx2.fillRect(8 + i * 12, 98, 10, 14);
    }
    ctx2.fillStyle = "#64748b";
    ctx2.font = "6.2px ui-monospace, monospace";
    ctx2.fillText("15-BIT BGR555 CGRAM · 16×16 OAM", 8, 122);

    // Stage 04: Live 60 FPS Auto-Bot Simulation
    meta3.textContent = "60 FPS Mode 1";
    st.pipeSim = new ArcadeSim(cfg, gid, seed, st.model.sinLut);
    for (let f = 0; f < 30; f++) {
      st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
    }
    drawStage4Frame();
  }

  function drawStage4Frame() {
    if (!st.pipeSim || !st.pipeEntry || !st.model) return;
    renderArcadeFrame(offCtx, {
      sim: st.pipeSim,
      genreId: st.pipeEntry.genreId,
      seed: st.pipeEntry.seed,
      prog: st.pipeEntry.prog,
      coding: false,
      paused: false,
      autoBot: true,
      sinLut: st.model.sinLut,
    });
    const ctx3 = c3.getContext("2d");
    ctx3.imageSmoothingEnabled = false;
    ctx3.drawImage(offscreen256, 0, 0, 256, 224, 0, 0, 160, 128);
  }

  // ---- Token-by-Token Top-8 Sampler Scrubber ----
  function renderTokenStep() {
    if (!st.activeGame || !st.activeGame.trace || !st.activeGame.trace.length) return;
    const trace = st.activeGame.trace;
    const idx = Math.max(0, Math.min(trace.length - 1, st.tokIdx));
    st.tokIdx = idx;
    tokRange.value = String(idx);
    tokBadge.textContent = `Step ${idx + 1} / ${trace.length}`;

    const rec = trace[idx];
    const ctx = tokCanvas.getContext("2d");
    const W = tokCanvas.width;
    const H = tokCanvas.height;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, W, H);

    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillStyle = "#94a3b8";
    const inName = rec.inTok >= 80 ? `<${GENRE_NAMES[rec.inTok - 80]}>` : (OP_NAMES[rec.inTok] || "START");
    ctx.fillText(`IN: ${inName}`, 8, 12);
    ctx.fillStyle = "#34d399";
    ctx.fillText(`EMIT: ▶ ${OP_NAMES[rec.outTok]}`, 132, 12);

    const nBars = Math.min(8, rec.top8Idx.length);
    const sumW = Math.max(1, rec.sumW || 1);
    for (let i = 0; i < nBars; i++) {
      const y = 20 + i * 13.5;
      const op = rec.top8Idx[i];
      const w = rec.weights ? rec.weights[i] : 31;
      const pct = (w / sumW) * 100;
      const picked = op === rec.outTok;

      ctx.font = picked ? "bold 7.5px ui-monospace, monospace" : "7.5px ui-monospace, monospace";
      ctx.fillStyle = picked ? "#34d399" : "#cbd5e1";
      ctx.fillText((picked ? "▶ " : "  ") + (OP_NAMES[op] || `OP_${op}`), 6, y + 8);

      const barX = 112;
      const barMaxW = 130;
      ctx.fillStyle = "#141c2e";
      ctx.fillRect(barX, y + 1, barMaxW, 8);
      ctx.fillStyle = picked ? "#34d399" : i === 0 ? "#f2c14e" : "#20e8f8";
      ctx.fillRect(barX, y + 1, Math.max(2, Math.round((barMaxW * pct) / 100)), 8);

      ctx.fillStyle = picked ? "#34d399" : "#94a3b8";
      ctx.fillText(`${pct.toFixed(0).padStart(3)}%`, barX + barMaxW + 8, y + 8);
    }

    tokCaption.textContent = rec.forcedHalt
      ? `Step ${idx + 1}: Reached 40-byte cap → forced HALT`
      : `Step ${idx + 1}: LFSR threshold ${rec.thresh}/${sumW} selected ${OP_NAMES[rec.outTok]} from Top-8 EXP_LUT weights`;
  }

  tokRange.addEventListener("input", () => {
    st.tokPlaying = false;
    tokPlayBtn.classList.remove("active");
    tokPlayBtn.setAttribute("aria-pressed", "false");
    tokPlayBtn.innerHTML = "<span>▶ Play</span>";
    st.tokIdx = Number(tokRange.value);
    renderTokenStep();
  });

  tokPlayBtn.addEventListener("click", () => {
    st.tokPlaying = !st.tokPlaying;
    tokPlayBtn.classList.toggle("active", st.tokPlaying);
    tokPlayBtn.setAttribute("aria-pressed", st.tokPlaying ? "true" : "false");
    tokPlayBtn.innerHTML = st.tokPlaying ? "<span>❚❚ Pause</span>" : "<span>▶ Play</span>";
  });

  function loop(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(60, ts - st.lastTs);
    st.lastTs = ts;

    if (st.visible && st.model) {
      if (st.pipeSim) {
        st.simAccumMs += dt;
        const frameMs = 1000 / 30;
        if (st.simAccumMs >= frameMs) {
          st.simAccumMs %= frameMs;
          st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
          st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
          if (st.pipeSim.status !== 0 || st.pipeSim.frame > 600) {
            st.pipeSim.reset();
            for (let f = 0; f < 24; f++) st.pipeSim.stepFrame(smartBotPad(st.pipeSim));
          }
          drawStage4Frame();
        }
      }

      if (st.tokPlaying && st.activeGame && st.activeGame.trace.length > 1) {
        st.tokAccumMs += dt;
        if (st.tokAccumMs >= 650) {
          st.tokAccumMs = 0;
          st.tokIdx = (st.tokIdx + 1) % st.activeGame.trace.length;
          renderTokenStep();
        }
      }
    }

    st.rafId = requestAnimationFrame(loop);
  }

  return {
    setModel(model) {
      st.model = model;
      st.pipeCache.clear();
      buildPipePills();
      renderPipeline(st.pipeGenre);
      if (!st.rafId) st.rafId = requestAnimationFrame(loop);
    },
    setActiveGame(game) {
      st.activeGame = game;
      if (game && game.trace && game.trace.length) {
        tokRange.max = String(game.trace.length - 1);
        st.tokIdx = 0;
        renderTokenStep();
      }
    },
    setVisible(vis) {
      st.visible = vis;
    },
  };
}
