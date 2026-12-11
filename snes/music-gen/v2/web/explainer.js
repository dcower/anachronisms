/**
 * Interactive Visual Pipeline Explainer for SNES AI Symphony (v2):
 *   1. 3-CPU Concurrency Timeline (SuperFX Engine A + B ~1.15s vs Bar Duration 1.76s–2.61s)
 *   2. Live Formant BRR Audition Lab (8 vocal/FM timbres synthesized live into 72 B Sony BRR)
 *   3. Live Persistent Hidden State h[2][64] Heatmap (128-byte musical memory)
 *   4. Interactive 16-Chord & 8-Arp Harmony Explorer (real multi-cycle BRR audition)
 */

import {
  CHORD_NAMES,
  ARP_NAMES,
  ARP_FEELS,
  DYN_NAMES,
  AI_TIMBRE_NAMES,
  AI_VOICE_ROLE_NAMES,
  DRUM_NAMES,
  EXPR_NAMES,
  STYLE_INFO,
  AI_TIMBRE_META,
  MIDI_BASE,
  midiToName,
  initSession,
  generateBar,
  cloneHiddenState,
  getAiHarmonicWeights,
  synthAiBrrPatch,
  decodeBrr,
} from "./music_engine.js";

const SUPERFX_BAR_SEC = 1.148;

function getThemeColors() {
  const isLight = document.documentElement.dataset.theme === "light";
  return {
    isLight,
    bg: isLight ? "#f4f6fb" : "#0b0f18",
    surface: isLight ? "#ffffff" : "#131926",
    grid: isLight ? "rgba(15,23,42,0.09)" : "rgba(255,255,255,0.07)",
    text: isLight ? "#0f172a" : "#eef1f6",
    muted: isLight ? "#475569" : "#98a2b3",
    dim: isLight ? "#64748b" : "#6b768b",
    gold: isLight ? "#b45309" : "#f2c14e",
    cyan: isLight ? "#0369a1" : "#20e8f8",
    emerald: isLight ? "#0f766e" : "#34d399",
    indigo: isLight ? "#4f46e5" : "#8b80f9",
    coral: isLight ? "#be123c" : "#fb7185",
    magenta: isLight ? "#a21caf" : "#e879f9",
  };
}

export function createMusicExplainer(model, synth) {
  // ---- 1. 3-CPU Concurrency Timeline ----
  const tlCanvas = document.getElementById("cpu-timeline-canvas");
  const tlPills = document.getElementById("timeline-style-pills");
  const tlStats = document.getElementById("timeline-stats");
  let tlStyleId = 0; // default Overworld
  let tlPhase = 0;

  const TIMELINE_STYLES = [0, 1, 2, 6]; // Overworld 120, Boss 136, Water 92, Cyber 128

  if (tlPills) {
    tlPills.innerHTML = TIMELINE_STYLES.map((sid, idx) => {
      const sp = model.styleMeta[sid];
      return `<button type="button" class="seg-btn${idx === 0 ? " active" : ""}" data-tl-style="${sid}">${sp.name} (${sp.bpm})</button>`;
    }).join("");
    tlPills.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-tl-style]");
      if (!btn) return;
      tlStyleId = Number(btn.dataset.tlStyle);
      tlPills.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      updateTimelineStats();
    });
  }

  function updateTimelineStats() {
    if (!tlStats) return;
    const sp = model.styleMeta[tlStyleId];
    const barDur = 240.0 / sp.bpm;
    const headroom = Math.max(0, ((barDur - SUPERFX_BAR_SEC) / barDur) * 100);
    tlStats.innerHTML = `
      <span>Bar Duration: <strong>${barDur.toFixed(2)}s</strong> (${sp.bpm} BPM)</span>
      <span>SuperFX Engine A + B: <strong class="gold">~1.15s</strong> (<span class="magenta">~2 ms BRR</span>)</span>
      <span>Real-Time Headroom: <strong class="emerald">${headroom.toFixed(0)}%</strong></span>
    `;
  }
  updateTimelineStats();

  function drawTimeline(dtSec) {
    if (!tlCanvas) return;
    const ctx = tlCanvas.getContext("2d");
    const w = tlCanvas.width;
    const h = tlCanvas.height;
    const pal = getThemeColors();
    const sp = model.styleMeta[tlStyleId];
    const barDur = 240.0 / sp.bpm;

    tlPhase = (tlPhase + dtSec / (barDur * 3)) % 1;

    ctx.fillStyle = pal.bg;
    ctx.fillRect(0, 0, w, h);

    const padL = 142;
    const padR = 16;
    const padT = 26;
    const plotW = w - padL - padR;
    const barW = plotW / 3;
    const laneH = 38;
    const laneGap = 12;

    ctx.font = "600 10px ui-monospace, Menlo, monospace";
    for (let b = 0; b < 3; b++) {
      const bx = padL + b * barW;
      ctx.strokeStyle = pal.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(bx, padT - 4);
      ctx.lineTo(bx, h - 10);
      ctx.stroke();

      ctx.fillStyle = pal.muted;
      ctx.fillText(`BAR N+${b} (${(b * barDur).toFixed(2)}s)`, bx + 6, 16);
    }

    const lanes = [
      { label: "SuperFX GSU-2", sub: "21.47 MHz · AI+BRR", color: pal.gold },
      { label: "Main 65C816", sub: "3.58 MHz · WRAM/IPC", color: pal.cyan },
      { label: "SPC700 + S-DSP", sub: "32 kHz · 30+2 BRR", color: pal.emerald },
    ];

    const sfxFrac = Math.min(0.92, SUPERFX_BAR_SEC / barDur);

    lanes.forEach((ln, idx) => {
      const ly = padT + idx * (laneH + laneGap);
      ctx.fillStyle = ln.color;
      ctx.font = "700 11px ui-monospace, Menlo, monospace";
      ctx.fillText(ln.label, 10, ly + 16);
      ctx.fillStyle = pal.dim;
      ctx.font = "500 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(ln.sub, 10, ly + 30);

      ctx.fillStyle = pal.surface;
      ctx.strokeStyle = pal.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(padL, ly, plotW, laneH, 6);
      ctx.fill();
      ctx.stroke();

      for (let b = 0; b < 3; b++) {
        const bx = padL + b * barW;
        if (idx === 0) {
          const cw = barW * sfxFrac - 12;
          ctx.fillStyle = pal.isLight ? "rgba(180,83,9,0.16)" : "rgba(242,193,78,0.22)";
          ctx.strokeStyle = pal.gold;
          ctx.beginPath();
          ctx.roundRect(bx + 2, ly + 4, cw, laneH - 8, 5);
          ctx.fill();
          ctx.stroke();

          // Tiny magenta Engine B BRR synthesis cap right after Engine A
          ctx.fillStyle = pal.magenta;
          ctx.beginPath();
          ctx.roundRect(bx + cw + 3, ly + 4, 8, laneH - 8, 3);
          ctx.fill();

          ctx.fillStyle = pal.text;
          ctx.font = "600 9.3px ui-monospace, Menlo, monospace";
          ctx.fillText(`Bar N+${b + 1} (30t)`, bx + 7, ly + 17);
          ctx.fillStyle = pal.gold;
          ctx.font = "500 8.8px ui-monospace, Menlo, monospace";
          ctx.fillText(`1.15s + 72B BRR`, bx + 7, ly + 29);

          const idleX = bx + cw + 14;
          const idleW = barW - cw - 18;
          if (idleW > 34) {
            ctx.fillStyle = pal.dim;
            ctx.font = "500 8.8px ui-monospace, Menlo, monospace";
            ctx.fillText(`Idle ${Math.round((1 - sfxFrac) * 100)}%`, idleX + 2, ly + 23);
          }
        } else if (idx === 1) {
          ctx.fillStyle = pal.isLight ? "rgba(3,105,161,0.10)" : "rgba(32,232,248,0.12)";
          ctx.fillRect(bx + 2, ly + 11, barW - 4, laneH - 22);
          ctx.fillStyle = pal.muted;
          ctx.font = "500 9px ui-monospace, Menlo, monospace";
          ctx.fillText("60 FPS 5-Track HUD", bx + 8, ly + 22);

          const ipcX = bx + barW * sfxFrac;
          ctx.fillStyle = pal.cyan;
          ctx.beginPath();
          ctx.roundRect(ipcX, ly + 4, 28, laneH - 8, 4);
          ctx.fill();
          ctx.fillStyle = pal.isLight ? "#ffffff" : "#081018";
          ctx.font = "700 8px ui-monospace, Menlo, monospace";
          ctx.fillText("IPC", ipcX + 6, ly + 22);
        } else {
          ctx.fillStyle = pal.isLight ? "rgba(15,118,110,0.14)" : "rgba(52,211,153,0.19)";
          ctx.strokeStyle = pal.emerald;
          ctx.beginPath();
          ctx.roundRect(bx + 2, ly + 4, barW - 4, laneH - 8, 5);
          ctx.fill();
          ctx.stroke();

          ctx.fillStyle = pal.text;
          ctx.font = "600 9.3px ui-monospace, Menlo, monospace";
          ctx.fillText(`Play Bar N+${b} (5-Trk + Vox)`, bx + 8, ly + 22);
        }
      }
    });

    const px = padL + tlPhase * plotW;
    ctx.strokeStyle = pal.coral;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, padT - 6);
    ctx.lineTo(px, h - 8);
    ctx.stroke();
  }

  // ---- 2. Interactive Live Formant BRR Audition Lab ----
  const brrTimbresEl = document.getElementById("brr-lab-timbres");
  const brrWaveCanvas = document.getElementById("brr-lab-wave-canvas");
  const brrHarmCanvas = document.getElementById("brr-lab-harm-canvas");
  const brrDescEl = document.getElementById("brr-lab-desc");
  const brrHexGrid = document.getElementById("brr-lab-hex-grid");
  const brrPlayBtn = document.getElementById("btn-brr-lab-play");
  const brrBreathBtn = document.getElementById("btn-brr-lab-breath");
  const brrPhaseVal = document.getElementById("brr-lab-phase-val");

  let selTimbre = 0; // CHOIR_AAH
  let labBarIdx = 0;
  let selStyleForPreview = 2; // Water by default for lush reverb

  function renderBrrLab() {
    const pal = getThemeColors();
    const meta = AI_TIMBRE_META[selTimbre];
    const harms = getAiHarmonicWeights(model, selTimbre, labBarIdx);
    const brr = synthAiBrrPatch(model, selTimbre, labBarIdx);
    const pcm = decodeBrr(brr);

    if (brrPhaseVal) brrPhaseVal.textContent = `Bar ${labBarIdx}`;

    if (brrWaveCanvas) {
      const ctx = brrWaveCanvas.getContext("2d");
      const w = brrWaveCanvas.width;
      const h = brrWaveCanvas.height;
      ctx.fillStyle = pal.bg;
      ctx.fillRect(0, 0, w, h);

      ctx.strokeStyle = pal.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.moveTo(w / 2, 16);
      ctx.lineTo(w / 2, h - 8);
      ctx.stroke();

      // 8 BRR block guides on Cycle 1
      ctx.strokeStyle = pal.isLight ? "rgba(15,23,42,0.05)" : "rgba(255,255,255,0.04)";
      for (let b = 1; b < 8; b++) {
        const bx = (b / 16) * w;
        ctx.beginPath();
        ctx.moveTo(bx, 18);
        ctx.lineTo(bx, h - 8);
        ctx.stroke();
      }

      ctx.beginPath();
      for (let i = 0; i < 256; i++) {
        const x = (i / 255) * w;
        const y = h / 2 - (pcm[i & 127] / 15500) * (h * 0.37);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = pal.magenta;
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.fillStyle = pal.muted;
      ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(`Decoded 128-Sample BRR (${meta.name})`, 8, 13);
      ctx.fillStyle = pal.emerald;
      ctx.fillText("Click-Free Loop (Filter 0 @ Blk 0)", w / 2 + 8, 13);
    }

    if (brrHarmCanvas) {
      const ctx = brrHarmCanvas.getContext("2d");
      const w = brrHarmCanvas.width;
      const h = brrHarmCanvas.height;
      ctx.fillStyle = pal.bg;
      ctx.fillRect(0, 0, w, h);

      const padL = 14;
      const padR = 14;
      const midY = 72;
      const maxBarH = 44;
      const colW = (w - padL - padR) / 8;

      ctx.fillStyle = pal.muted;
      ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(`Phase-Balanced Harmonics k=1..8 (Breath LFO Bar ${labBarIdx})`, padL, 14);

      ctx.strokeStyle = pal.grid;
      ctx.beginPath();
      ctx.moveTo(padL, midY);
      ctx.lineTo(w - padR, midY);
      ctx.stroke();

      for (let j = 0; j < 8; j++) {
        const val = harms[j];
        const bh = Math.round((Math.abs(val) / 127) * maxBarH);
        const x = padL + j * colW + 5;
        const bw = colW - 10;
        ctx.fillStyle = val >= 0 ? (j === 0 ? pal.gold : pal.magenta) : pal.cyan;
        if (val >= 0) {
          ctx.fillRect(x, midY - bh, bw, Math.max(2, bh));
        } else {
          ctx.fillRect(x, midY, bw, Math.max(2, bh));
        }

        ctx.fillStyle = pal.text;
        ctx.font = "600 8.5px ui-monospace, Menlo, monospace";
        ctx.fillText(String(val), x + 2, val >= 0 ? midY - bh - 4 : midY + bh + 10);
        ctx.fillStyle = pal.dim;
        ctx.fillText(`k=${j + 1}`, x + 4, h - 5);
      }
    }

    if (brrDescEl) {
      brrDescEl.innerHTML = `<strong>${meta.name}</strong> · <span class="magenta">${meta.formant}</span> · ${meta.desc}`;
    }

    if (brrHexGrid) {
      let html = "";
      for (let b = 0; b < 8; b++) {
        const off = b * 9;
        const hdr = brr[off];
        const shift = (hdr >> 4) & 0x0f;
        const flt = (hdr >> 2) & 0x03;
        const end = hdr & 0x01;
        let bytesStr = "";
        for (let k = 1; k < 9; k++) {
          bytesStr += brr[off + k].toString(16).toUpperCase().padStart(2, "0");
          if (k < 8) bytesStr += " ";
        }
        html += `
          <div class="brr-blk-cell">
            <div class="brr-blk-head">
              <span>BLK ${b} · F${flt} S${shift}${end ? "·END" : ""}</span>
              <span class="brr-blk-hdr">$${hdr.toString(16).toUpperCase().padStart(2, "0")}</span>
            </div>
            <div class="brr-blk-bytes">${bytesStr}</div>
          </div>
        `;
      }
      brrHexGrid.innerHTML = html;
    }
  }

  if (brrTimbresEl) {
    brrTimbresEl.innerHTML = AI_TIMBRE_META.map(
      (t) => `<button type="button" class="harm-chip${t.id === selTimbre ? " active" : ""}" data-timbre-id="${t.id}">${t.name}</button>`
    ).join("");
    brrTimbresEl.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-timbre-id]");
      if (!btn) return;
      selTimbre = Number(btn.dataset.timbreId);
      brrTimbresEl.querySelectorAll(".harm-chip").forEach((b) => b.classList.toggle("active", b === btn));
      renderBrrLab();
      synth.auditionAiTimbre(selTimbre, labBarIdx, selStyleForPreview);
    });
  }

  if (brrBreathBtn) {
    brrBreathBtn.addEventListener("click", () => {
      labBarIdx = (labBarIdx + 1) & 7;
      renderBrrLab();
      synth.auditionAiTimbre(selTimbre, labBarIdx, selStyleForPreview);
    });
  }

  if (brrPlayBtn) {
    brrPlayBtn.addEventListener("click", () => {
      synth.auditionAiTimbre(selTimbre, labBarIdx, selStyleForPreview);
    });
  }

  renderBrrLab();

  // ---- 3. Live Persistent Hidden State h[2][64] Heatmap ----
  const hCanvas = document.getElementById("hstate-canvas");
  const hMeta = document.getElementById("hstate-meta");
  const hMorphBtn = document.getElementById("btn-hstate-morph");

  let currentH = [new Int8Array(64), new Int8Array(64)];
  let prevH = [new Int8Array(64), new Int8Array(64)];
  let hLabel = "Waiting for Bar 1…";

  function drawHiddenState() {
    if (!hCanvas) return;
    const ctx = hCanvas.getContext("2d");
    const w = hCanvas.width;
    const h = hCanvas.height;
    const pal = getThemeColors();

    ctx.fillStyle = pal.bg;
    ctx.fillRect(0, 0, w, h);

    const padL = 62;
    const padR = 14;
    const cellW = (w - padL - padR) / 64;
    const rowH = 32;
    const rowY = [24, 72];

    ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
    ctx.fillStyle = pal.muted;
    ctx.fillText("64 dims/layer (blue = −127 · neutral = 0 · gold/teal = +127)", padL, 14);

    let sumAbs = 0;
    let sumDelta = 0;
    for (let l = 0; l < 2; l++) {
      ctx.fillStyle = l === 0 ? pal.cyan : pal.gold;
      ctx.font = "700 10.5px ui-monospace, Menlo, monospace";
      ctx.fillText(`Layer ${l}`, 10, rowY[l] + 15);
      ctx.fillStyle = pal.dim;
      ctx.font = "500 9px ui-monospace, Menlo, monospace";
      ctx.fillText("64 B", 10, rowY[l] + 27);

      for (let i = 0; i < 64; i++) {
        const v = currentH[l][i];
        const dv = Math.abs(v - prevH[l][i]);
        sumAbs += Math.abs(v);
        sumDelta += dv;

        const norm = v / 127;
        let fill;
        if (norm >= 0) {
          const a = Math.min(1, 0.14 + norm * 0.86);
          fill = l === 0
            ? `rgba(242, 193, 78, ${a.toFixed(2)})`
            : `rgba(52, 211, 153, ${a.toFixed(2)})`;
        } else {
          const a = Math.min(1, 0.14 + (-norm) * 0.86);
          fill = l === 0
            ? `rgba(32, 168, 248, ${a.toFixed(2)})`
            : `rgba(139, 128, 249, ${a.toFixed(2)})`;
        }
        const x = padL + i * cellW;
        ctx.fillStyle = fill;
        ctx.fillRect(x, rowY[l], Math.max(1, cellW - 1), rowH);

        if (dv > 8) {
          ctx.fillStyle = pal.coral;
          ctx.fillRect(x, rowY[l] + rowH + 2, Math.max(1, cellW - 1), 3);
        }
      }
    }

    const avgMag = (sumAbs / 128).toFixed(1);
    const avgDelta = (sumDelta / 128).toFixed(1);
    if (hMeta) {
      hMeta.textContent = `${hLabel} · mean |h| = ${avgMag} · Δ/bar = ${avgDelta}`;
    }
  }

  function updateHiddenState(hArr, label) {
    prevH = cloneHiddenState(currentH);
    currentH = cloneHiddenState(hArr);
    hLabel = label;
    drawHiddenState();
  }

  if (hMorphBtn) {
    const morphSeq = [0, 1, 2, 3, 6, 7];
    let morphIdx = 0;
    let demoSess = initSession(42);
    hMorphBtn.addEventListener("click", () => {
      const sid = morphSeq[morphIdx % morphSeq.length];
      const arcIdx = morphIdx & 15;
      const sec = model.songArcSection[arcIdx];
      const ppos = model.songArcPos[arcIdx];
      const res = generateBar(model, sid, sec, ppos, 1, demoSess.h, demoSess.rng);
      demoSess.rng = res.rng;
      morphIdx++;
      updateHiddenState(demoSess.h, `Morph Step #${morphIdx} · ${STYLE_INFO[sid].name}`);
    });
  }

  // ---- 4. Interactive 16-Chord & 8-Arp Harmony Explorer ----
  const chordGrid = document.getElementById("harmony-chord-grid");
  const arpGrid = document.getElementById("harmony-arp-grid");
  const harmCanvas = document.getElementById("harmony-canvas");
  const harmReadout = document.getElementById("harmony-readout");
  const harmPlayBtn = document.getElementById("btn-harmony-play");

  let selChord = 0; // Cadd9
  let selArp = 1;   // Harp Sweep

  function renderHarmonyMatrix() {
    if (!harmCanvas) return;
    const ctx = harmCanvas.getContext("2d");
    const w = harmCanvas.width;
    const h = harmCanvas.height;
    const pal = getThemeColors();

    ctx.fillStyle = pal.bg;
    ctx.fillRect(0, 0, w, h);

    const notes = model.chordNotes[selChord];
    const pat = model.arpPatterns[selArp];
    const padL = 96;
    const padR = 10;
    const padT = 22;
    const colW = (w - padL - padR) / 8;
    const rowH = 26;
    const rows = [
      { label: `Top (${midiToName(notes[2])})`, bit: 0x04, midi: notes[2], color: pal.cyan },
      { label: `Mid (${midiToName(notes[1])})`, bit: 0x02, midi: notes[1], color: pal.emerald },
      { label: `Low (${midiToName(notes[0])})`, bit: 0x01, midi: notes[0], color: pal.gold },
    ];

    ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
    for (let s = 0; s < 8; s++) {
      ctx.fillStyle = s % 2 === 0 ? pal.text : pal.dim;
      ctx.fillText(`Step ${s + 1}`, padL + s * colW + 4, 14);
    }

    rows.forEach((r, ri) => {
      const y = padT + ri * (rowH + 6);
      ctx.fillStyle = pal.muted;
      ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(r.label, 6, y + 16);

      for (let s = 0; s < 8; s++) {
        const x = padL + s * colW + 2;
        const cmd = pat[s];
        const isHold = cmd === 0x10;
        const isOct = (cmd & 0x08) !== 0;
        const active = !isHold && (cmd & r.bit) !== 0;

        ctx.fillStyle = pal.surface;
        ctx.strokeStyle = pal.grid;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(x, y, colW - 4, rowH, 5);
        ctx.fill();
        ctx.stroke();

        if (active) {
          ctx.fillStyle = r.color;
          ctx.beginPath();
          ctx.roundRect(x + 2, y + 2, colW - 8, rowH - 4, 4);
          ctx.fill();
          ctx.fillStyle = pal.isLight ? "#ffffff" : "#090d14";
          ctx.font = "700 9px ui-monospace, Menlo, monospace";
          const txt = isOct ? "+8va" : "KON";
          ctx.fillText(txt, x + 7, y + 16);
        } else if (isHold) {
          ctx.fillStyle = pal.isLight ? "rgba(15,23,42,0.08)" : "rgba(255,255,255,0.08)";
          ctx.fillRect(x + 3, y + 10, colW - 10, 6);
        }
      }
    });

    if (harmReadout) {
      const pitches = notes.map((m) => {
        const p = model.sdspPitch[Math.max(0, Math.min(47, m - MIDI_BASE))];
        return `${midiToName(m)} (0x${p.toString(16).toUpperCase().padStart(4, "0")})`;
      });
      harmReadout.innerHTML = `
        <strong>${CHORD_NAMES[selChord]}</strong> · <span>${ARP_NAMES[selArp]}</span> · ${ARP_FEELS[selArp]}
        <span class="harm-pitch-list">VxPITCH: ${pitches.join(" · ")}</span>
      `;
    }
  }

  function triggerHarmonyPreview() {
    renderHarmonyMatrix();
    synth.previewChordArp(selChord, selArp, selStyleForPreview);
  }

  if (chordGrid) {
    chordGrid.innerHTML = CHORD_NAMES.map(
      (name, i) => `<button type="button" class="harm-chip${i === selChord ? " active" : ""}" data-chord-id="${i}">${name}</button>`
    ).join("");
    chordGrid.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-chord-id]");
      if (!btn) return;
      selChord = Number(btn.dataset.chordId);
      chordGrid.querySelectorAll(".harm-chip").forEach((b) => b.classList.toggle("active", b === btn));
      triggerHarmonyPreview();
    });
  }

  if (arpGrid) {
    arpGrid.innerHTML = ARP_NAMES.map(
      (name, i) => `<button type="button" class="harm-chip${i === selArp ? " active" : ""}" data-arp-id="${i}">${name}</button>`
    ).join("");
    arpGrid.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-arp-id]");
      if (!btn) return;
      selArp = Number(btn.dataset.arpId);
      arpGrid.querySelectorAll(".harm-chip").forEach((b) => b.classList.toggle("active", b === btn));
      triggerHarmonyPreview();
    });
  }

  if (harmPlayBtn) {
    harmPlayBtn.addEventListener("click", () => {
      triggerHarmonyPreview();
    });
  }

  renderHarmonyMatrix();

  // ---- 5. Compact 30-Slot Masked-Vocab Bar Map ----
  const slotGridEl = document.getElementById("slotmap-grid");
  const slotDetailEl = document.getElementById("slotmap-detail");
  const slotBadgeEl = document.getElementById("slotmap-bar-badge");

  const SLOT_META = [
    { idx: 0,  short: "CHD 1",  role: "Chord (Beats 1–2)",   cls: "chord", lo: 0,  hi: 15 },
    { idx: 1,  short: "CHD 2",  role: "Chord (Beats 3–4)",   cls: "chord", lo: 0,  hi: 15 },
    { idx: 2,  short: "ARP",    role: "Arpeggio Pattern",    cls: "arp",   lo: 16, hi: 23 },
    { idx: 3,  short: "DYN",    role: "Bar Dynamics",        cls: "dyn",   lo: 24, hi: 27 },
    { idx: 4,  short: "VOWEL",  role: "AI BRR Vowel Timbre", cls: "vowel", lo: 28, hi: 35 },
    { idx: 5,  short: "CHOIR",  role: "AI Choir Voice Role", cls: "choir", lo: 36, hi: 39 },
    { idx: 6,  short: "DRM 1",  role: "Drums (Beat 1)",      cls: "drum",  lo: 40, hi: 47 },
    { idx: 7,  short: "DRM 2",  role: "Drums (Beat 2)",      cls: "drum",  lo: 40, hi: 47 },
    { idx: 8,  short: "DRM 3",  role: "Drums (Beat 3)",      cls: "drum",  lo: 40, hi: 47 },
    { idx: 9,  short: "DRM 4",  role: "Drums (Beat 4)",      cls: "drum",  lo: 40, hi: 47 },
    ...Array.from({ length: 8 }, (_, s) => ({
      idx: 10 + s, short: `BAS ${s + 1}`, role: `Bass (8th Step ${s + 1})`, cls: "bass", lo: 48, hi: 63,
    })),
    ...Array.from({ length: 8 }, (_, s) => ({
      idx: 18 + s, short: `LD ${s + 1}`, role: `Lead (8th Step ${s + 1})`, cls: "lead", lo: 64, hi: 91,
    })),
    ...Array.from({ length: 4 }, (_, b) => ({
      idx: 26 + b, short: `EXP ${b + 1}`, role: `16th-Note Expr (Beat ${b + 1})`, cls: "expr", lo: 92, hi: 95,
    })),
  ];

  let activeBarData = null;
  let selectedSlot = 4; // Default to Slot 4 (AI BRR Vowel) for immediate insight

  function decodeSlotToken(slotIdx, tok) {
    if (tok === undefined || tok === null) return "—";
    if (slotIdx <= 1) return CHORD_NAMES[(tok - 0) & 15] || `#${tok}`;
    if (slotIdx === 2) return ARP_NAMES[(tok - 16) & 7] || `#${tok}`;
    if (slotIdx === 3) return DYN_NAMES[(tok - 24) & 3] || `#${tok}`;
    if (slotIdx === 4) return AI_TIMBRE_NAMES[(tok - 28) & 7] || `#${tok}`;
    if (slotIdx === 5) return AI_VOICE_ROLE_NAMES[(tok - 36) & 3] || `#${tok}`;
    if (slotIdx <= 9) return DRUM_NAMES[(tok - 40) & 7] || `#${tok}`;
    if (slotIdx <= 17) {
      if (tok === 48) return "Rest";
      if (tok === 49) return "Hold";
      return midiToName(36 + (tok - 50));
    }
    if (slotIdx <= 25) {
      if (tok === 64) return "Rest";
      if (tok === 65) return "Hold";
      return midiToName(60 + (tok - 66));
    }
    return EXPR_NAMES[(tok - 92) & 3] || `#${tok}`;
  }

  function renderSlotDetail() {
    if (!slotDetailEl) return;
    const meta = SLOT_META[selectedSlot] || SLOT_META[0];
    const bounds = (model.slotBounds && model.slotBounds[meta.idx]) || [meta.lo, meta.hi];
    const lo = bounds[0];
    const hi = bounds[1];
    const width = hi - lo + 1;
    const savedPct = Math.round(((96 - width) / 96) * 100);
    const tok = activeBarData?.tokens ? activeBarData.tokens[meta.idx] : null;
    const decoded = tok !== null ? decodeSlotToken(meta.idx, tok) : "—";
    const pctLeft = ((lo / 96) * 100).toFixed(2);
    const pctWidth = ((width / 96) * 100).toFixed(2);
    const pctTok = tok !== null ? (((tok + 0.5) / 96) * 100).toFixed(2) : null;

    slotDetailEl.innerHTML = `
      <div class="smd-top">
        <div class="smd-kv"><span>Slot</span><strong class="mono">#${String(meta.idx).padStart(2, "0")} &middot; ${meta.role}</strong></div>
        <div class="smd-kv"><span>Chosen Token</span><strong class="mono">${tok !== null ? `#${tok} (${decoded})` : "—"}</strong></div>
        <div class="smd-kv"><span>LM_HEAD Slice</span><strong class="mono">[${lo}..${hi}] (${width}/96 rows &middot; ${savedPct}% skipped)</strong></div>
      </div>
      <div class="smd-mask-bar" aria-label="Active LM_HEAD token slice within 96-token vocabulary">
        <span class="smd-axis mono">0</span>
        <div class="smd-track">
          <div class="smd-slice is-${meta.cls}" style="left:${pctLeft}%;width:${pctWidth}%;"></div>
          ${pctTok !== null ? `<div class="smd-pin" style="left:${pctTok}%;" title="Chosen token #${tok}"></div>` : ""}
        </div>
        <span class="smd-axis mono">95</span>
      </div>
    `;
  }

  function renderSlotMap() {
    if (!slotGridEl) return;
    const toks = activeBarData?.tokens || null;
    if (slotBadgeEl && activeBarData) {
      const styleName = STYLE_INFO[activeBarData.styleId]?.name || "Symphony";
      slotBadgeEl.textContent = `Bar ${String((activeBarData.barIndex || 0) + 1).padStart(3, "0")} · ${styleName} (${activeBarData.sectionShort || "A"})`;
    }

    slotGridEl.innerHTML = SLOT_META.map((m) => {
      const tok = toks ? toks[m.idx] : null;
      const val = tok !== null ? decodeSlotToken(m.idx, tok) : "—";
      const isSel = m.idx === selectedSlot;
      return `
        <button type="button" class="sm-cell is-${m.cls}${isSel ? " is-selected" : ""}" data-slot-idx="${m.idx}"
                title="Slot ${m.idx}: ${m.role} · Slice [${m.lo}..${m.hi}]">
          <span class="sm-top"><em>${String(m.idx).padStart(2, "0")}</em><span>${m.short}</span></span>
          <strong class="sm-val">${val}</strong>
          <span class="sm-id">${tok !== null ? `#${tok}` : `[${m.lo}..${m.hi}]`}</span>
        </button>
      `;
    }).join("");

    renderSlotDetail();
  }

  slotGridEl?.addEventListener("pointerover", (e) => {
    const btn = e.target.closest("[data-slot-idx]");
    if (!btn) return;
    const idx = Number(btn.dataset.slotIdx);
    if (idx !== selectedSlot) {
      selectedSlot = idx;
      slotGridEl.querySelectorAll("[data-slot-idx]").forEach((b) => {
        b.classList.toggle("is-selected", Number(b.dataset.slotIdx) === selectedSlot);
      });
      renderSlotDetail();
    }
  });

  slotGridEl?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-slot-idx]");
    if (!btn) return;
    selectedSlot = Number(btn.dataset.slotIdx);
    slotGridEl.querySelectorAll("[data-slot-idx]").forEach((b) => {
      b.classList.toggle("is-selected", Number(b.dataset.slotIdx) === selectedSlot);
    });
    renderSlotDetail();
  });

  renderSlotMap();

  window.addEventListener("anach-theme-change", () => {
    drawTimeline(0);
    renderBrrLab();
    drawHiddenState();
    renderHarmonyMatrix();
  });

  return {
    tick(dtSec) {
      drawTimeline(dtSec);
    },
    setActiveStyle(styleId) {
      selStyleForPreview = styleId;
    },
    setActiveBar(bar) {
      if (!bar) return;
      activeBarData = bar;
      renderSlotMap();
    },
    updateHiddenState,
    redraw() {
      drawTimeline(0);
      renderBrrLab();
      drawHiddenState();
      renderHarmonyMatrix();
    },
  };
}
