/**
 * Main controller for SNES AI Music (Infinite 4-Track 3-CPU SNES Composer).
 *
 * Orchestrates:
 *   - Pure-integer 1.58-bit MinGRU bar composer (web/music_engine.js)
 *   - Web Audio 8-voice Sony S-DSP synthesizer & stereo FIR echo (web/sdsp_synth.js)
 *   - Sample-accurate infinite lookahead double-buffer scheduler
 *   - Live 256×224 SNES Piano-Roll Tracker, VU meters, and oscilloscope canvas
 *   - Real-time 3-CPU concurrency gauges, 4-track mixer, and gamepad controls
 *   - Interactive Visual Pipeline explainer & Inside the Assembly walkthrough
 */

import {
  STYLE_INFO,
  TEMP_NAMES,
  TEMP_VALUES,
  PATCH_NAMES,
  TRANSPOSE_KEYS,
  ECHO_MODES,
  loadMusicModel,
  initSession,
  generateBar,
  decodeBar,
  cloneHiddenState,
} from "./music_engine.js";
import { SnesSdspSynth, renderSessionToWavBlob } from "./sdsp_synth.js";
import { createMusicExplainer } from "./explainer.js";
import { createMusicCodeTour } from "./code_tour.js";

const SUPERFX_BAR_SEC = 0.921;

async function boot() {
  const loadingOverlay = document.getElementById("loading-overlay");
  let model;
  try {
    model = await loadMusicModel("./ml/out/music_llm.bin");
  } catch (err) {
    if (loadingOverlay) {
      loadingOverlay.textContent = `Error loading music_llm.bin: ${err.message}`;
    }
    console.error(err);
    return;
  }

  const synth = new SnesSdspSynth(model);
  const explainer = createMusicExplainer(model, synth);
  const codeTour = createMusicCodeTour(model);

  // Composer session state (persistent h[2][64], never reset on style morph!)
  let seedCounter = 100;
  let session = initSession(seedCounter);
  let activeStyleId = 0;      // currently playing bar's style
  let targetStyleId = 0;      // queued style for next composed bar (live morph)
  let tempIdx = 1;            // 0=Pure, 1=Balanced, 2=Creative, 3=Wild
  let transposeIdx = 0;       // index into TRANSPOSE_KEYS

  // Double-buffered bars & rolling history for WAV export
  let activeBar = null;       // decoded Bar N currently playing
  let nextBar = null;         // decoded Bar N+1 composed by SuperFX ahead of downbeat
  let sessionHistory = [];    // array of { tokens, styleId } for WAV export

  // Transport & lookahead scheduler state
  let isPlaying = false;
  let schedulerTimer = null;
  let currentStep = 0;        // 0..7 next step to schedule
  let nextStepTime = 0;       // Web Audio ctx.currentTime of next step
  let barStartTime = 0;       // Web Audio ctx.currentTime of Bar N step 0
  let barDurationSec = 240 / 124;
  let nextBarComposed = false;
  let ipcFlash = 0;           // 0..1 visual pulse when 65C816 streams Bar N+1
  let previewPhase = 0;       // idle preview sweep when paused
  let sfxComposeFrac = 1.0;   // 0..1 SuperFX compose animation during bar

  // DOM references
  const canvas = document.getElementById("tracker-canvas");
  const ctx2d = canvas.getContext("2d");
  const styleBar = document.getElementById("style-morph-bar");
  const playBtn = document.getElementById("btn-play-toggle");
  const playIcon = document.getElementById("play-hero-icon");
  const playLabel = document.getElementById("play-hero-label");
  const morphPill = document.getElementById("morph-status-pill");
  const morphText = document.getElementById("morph-status-text");
  const wavBarCount = document.getElementById("wav-bar-count");
  const viewportFrame = document.getElementById("viewport-frame");
  const crtToggle = document.getElementById("btn-crt-toggle");

  // 3-CPU Monitor elements
  const cpuHeadroomBadge = document.getElementById("cpu-headroom-badge");
  const cpu1Status = document.getElementById("cpu1-status");
  const cpu1Bar = document.getElementById("cpu1-bar");
  const cpu1Sub = document.getElementById("cpu1-sub");
  const cpu2Status = document.getElementById("cpu2-status");
  const cpu2Bar = document.getElementById("cpu2-bar");
  const cpu3Status = document.getElementById("cpu3-status");
  const voiceLeds = Array.from(document.querySelectorAll("#voice-leds .v-led"));

  // Mixer elements
  const mixerChordBadge = document.getElementById("mixer-chord-badge");
  const patchLeadEl = document.getElementById("patch-lead");
  const patchChordsEl = document.getElementById("patch-chords");
  const patchBassEl = document.getElementById("patch-bass");
  const vuEls = {
    lead: document.getElementById("vu-lead"),
    chords: document.getElementById("vu-chords"),
    bass: document.getElementById("vu-bass"),
    drums: document.getElementById("vu-drums"),
  };

  // Controls
  const tempSelector = document.getElementById("temp-selector");
  const tempValEl = document.getElementById("ctrl-temp-val");
  const echoSelector = document.getElementById("echo-selector");
  const echoValEl = document.getElementById("ctrl-echo-val");
  const keySelect = document.getElementById("key-select");
  const keyValEl = document.getElementById("ctrl-key-val");
  const tempoSlider = document.getElementById("tempo-slider");
  const bpmValEl = document.getElementById("ctrl-bpm-val");
  const bpmAutoBtn = document.getElementById("btn-bpm-auto");

  // Build 8-style morph bar
  styleBar.innerHTML = STYLE_INFO.map((s) => {
    const sp = model.styleMeta[s.id];
    return `
      <button type="button" class="style-pill${s.id === 0 ? " active" : ""}" data-style-id="${s.id}" style="--pill-accent:${s.accent}">
        <span class="style-pill-name">${s.name}</span>
        <span class="style-pill-meta">${sp.bpm} BPM</span>
      </button>
    `;
  }).join("");

  // Populate Key Transposer
  keySelect.innerHTML = TRANSPOSE_KEYS.map(
    (k, i) => `<option value="${i}">${k.label}</option>`
  ).join("");

  // Helper: compose next bar from persistent hidden state h[2][64]
  function composeOneBar(styleId) {
    const barIndex = session.barIndex;
    const res = generateBar(model, styleId, barIndex & 3, tempIdx, session.h, session.rng);
    session.rng = res.rng;
    session.barIndex = barIndex + 1;
    const dec = decodeBar(model, res.barTokens, styleId, barIndex);
    dec.hSnapshot = cloneHiddenState(session.h);

    sessionHistory.push({ tokens: res.barTokens.slice(), styleId });
    if (sessionHistory.length > 48) {
      sessionHistory.shift();
    }
    if (wavBarCount) wavBarCount.textContent = String(sessionHistory.length);
    return dec;
  }

  function primeInitialBars(resetSeed = false) {
    if (resetSeed) {
      seedCounter = (seedCounter + 17) & 0x7fff;
      session = initSession(seedCounter);
      sessionHistory = [];
    }
    activeStyleId = targetStyleId;
    activeBar = composeOneBar(activeStyleId);
    nextBar = composeOneBar(targetStyleId);
    nextBarComposed = true;
    sfxComposeFrac = 1.0;

    explainer.setActiveStyle(activeStyleId);
    explainer.updateHiddenState(
      activeBar.hSnapshot,
      `Bar ${String(activeBar.barIndex + 1).padStart(3, "0")} · ${STYLE_INFO[activeStyleId].name}`,
      activeStyleId
    );
    codeTour.setActiveBar(activeBar);
    syncUiState();
  }

  function syncStylePills() {
    const isMorphing = targetStyleId !== activeStyleId;
    styleBar.querySelectorAll(".style-pill").forEach((btn) => {
      const id = Number(btn.dataset.styleId);
      btn.classList.toggle("active", id === activeStyleId);
      btn.classList.toggle("queued", isMorphing && id === targetStyleId);
    });

    const actInfo = STYLE_INFO[activeStyleId];
    const tgtInfo = STYLE_INFO[targetStyleId];
    const barNum = activeBar ? String(activeBar.barIndex + 1).padStart(3, "0") : "001";
    if (isMorphing) {
      morphPill.classList.add("is-morphing");
      morphText.textContent = `MORPHING → ${tgtInfo.name.toUpperCase()} (NEXT BAR)`;
    } else {
      morphPill.classList.remove("is-morphing");
      morphText.textContent = `${actInfo.name.toUpperCase()} · BAR ${barNum} · ${activeBar ? activeBar.phraseShort : "A"}`;
    }
  }

  function syncUiState() {
    syncStylePills();
    const spec = model.styleMeta[activeStyleId];
    const bpm = synth.getEffectiveBpm(activeStyleId);
    barDurationSec = 240.0 / bpm;

    const headroom = Math.max(0, Math.round(((barDurationSec - SUPERFX_BAR_SEC) / barDurationSec) * 100));
    cpuHeadroomBadge.textContent = `${headroom}% Headroom`;
    cpu3Status.textContent = `8 BRR Voices · ${synth.getEchoMode().label} Echo`;

    patchLeadEl.textContent = PATCH_NAMES.lead[spec.leadPatch];
    patchChordsEl.textContent = PATCH_NAMES.chord[spec.chordPatch];
    patchBassEl.textContent = PATCH_NAMES.bass[spec.bassPatch];

    if (activeBar) {
      mixerChordBadge.textContent = `Chord: ${activeBar.chordLabel} · ${activeBar.arpName}`;
    }

    tempValEl.textContent = `${TEMP_NAMES[tempIdx]} · ${TEMP_VALUES[tempIdx].toFixed(2)}`;
    tempSelector.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.temp) === tempIdx);
    });

    const echoMode = synth.getEchoMode();
    echoValEl.textContent = echoMode.label;
    echoSelector.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.echo === echoMode.id);
    });

    keySelect.value = String(transposeIdx);
    keyValEl.textContent = TRANSPOSE_KEYS[transposeIdx].label.split(" ")[0];

    tempoSlider.value = String(bpm);
    bpmValEl.textContent = synth.tempoOverrideBpm ? `${bpm} BPM` : `${bpm} BPM (Auto)`;
    bpmAutoBtn.classList.toggle("is-auto", !synth.tempoOverrideBpm);
  }

  function requestStyleMorph(newStyleId) {
    targetStyleId = ((newStyleId % 8) + 8) % 8;
    if (!isPlaying) {
      // When paused, morph the persistent hidden state immediately onto Bar 1/2 so the user sees the new style right away!
      activeStyleId = targetStyleId;
      activeBar = composeOneBar(activeStyleId);
      nextBar = composeOneBar(activeStyleId);
      nextBarComposed = true;
      explainer.setActiveStyle(activeStyleId);
      explainer.updateHiddenState(
        activeBar.hSnapshot,
        `Morphed → ${STYLE_INFO[activeStyleId].name} (Bar ${activeBar.barIndex + 1})`,
        activeStyleId
      );
      codeTour.setActiveBar(activeBar);
      syncUiState();
      return;
    }

    // While playing: if Bar N+1 hasn't been composed yet, it will naturally pick up targetStyleId;
    // if Bar N+1 was already pre-composed with the old style and we're still early in Bar N, re-compose Bar N+1 cleanly!
    if (currentStep <= 5) {
      // Re-compose next bar with targetStyleId (keeping continuous hidden state!)
      nextBar = composeOneBar(targetStyleId);
      nextBarComposed = true;
      ipcFlash = 1.0;
    }
    syncStylePills();
  }

  function startPlayback() {
    const ctx = synth.ensureContext();
    if (!ctx) return;
    isPlaying = true;
    playBtn.classList.add("is-playing");
    playBtn.setAttribute("aria-pressed", "true");
    playIcon.textContent = "❚❚";
    playLabel.textContent = "Pause AI Composer";
    document.getElementById("pad-start")?.classList.add("active");

    currentStep = 0;
    barStartTime = ctx.currentTime + 0.06;
    nextStepTime = barStartTime;
    nextBarComposed = !!nextBar;
    sfxComposeFrac = 0;

    if (schedulerTimer) clearInterval(schedulerTimer);
    schedulerTimer = setInterval(schedulerTick, 25);
    schedulerTick();
  }

  function stopPlayback() {
    isPlaying = false;
    if (schedulerTimer) {
      clearInterval(schedulerTimer);
      schedulerTimer = null;
    }
    synth.stopAllVoices();
    playBtn.classList.remove("is-playing");
    playBtn.setAttribute("aria-pressed", "false");
    playIcon.textContent = "▶";
    playLabel.textContent = "Play Infinite AI Music";
    document.getElementById("pad-start")?.classList.remove("active");
  }

  function togglePlayback() {
    if (isPlaying) stopPlayback();
    else startPlayback();
  }

  function schedulerTick() {
    if (!isPlaying || !synth.ctx) return;
    const lookaheadSec = 0.14;
    const now = synth.ctx.currentTime;

    while (nextStepTime < now + lookaheadSec) {
      const bpm = synth.getEffectiveBpm(activeBar.styleId);
      const stepDur = 30.0 / bpm;
      barDurationSec = stepDur * 8;

      if (currentStep === 0) {
        barStartTime = nextStepTime;
        // Schedule asynchronous SuperFX composition of Bar N+1 mid-bar (just like hardware double-buffering)
        if (!nextBarComposed) {
          nextBar = composeOneBar(targetStyleId);
          nextBarComposed = true;
          ipcFlash = 1.0;
        }
      }

      synth.scheduleStep(activeBar, currentStep, nextStepTime, stepDur);

      nextStepTime += stepDur;
      currentStep++;

      // Advance to Bar N+1 seamlessly at the barline
      if (currentStep >= 8) {
        currentStep = 0;
        activeBar = nextBar;
        activeStyleId = activeBar.styleId;
        nextBar = composeOneBar(targetStyleId);
        nextBarComposed = true;
        ipcFlash = 1.0;

        explainer.setActiveStyle(activeStyleId);
        explainer.updateHiddenState(
          activeBar.hSnapshot,
          `Bar ${String(activeBar.barIndex + 1).padStart(3, "0")} · ${STYLE_INFO[activeStyleId].name}`,
          activeStyleId
        );
        codeTour.setActiveBar(activeBar);
        syncUiState();
      }
    }
  }

  // ---- 256×224 SNES Mode 1 Tracker Viewport Renderer ----
  const waveBuf = new Uint8Array(128);

  function drawTrackerCanvas(dtSec) {
    const w = 256;
    const h = 224;
    const spec = model.styleMeta[activeStyleId];
    const accent = spec.accent;
    const bgHex = spec.bg;

    // Background fill
    ctx2d.fillStyle = "#080b12";
    ctx2d.fillRect(0, 0, w, h);

    // Top Header Bar (y=0..24)
    ctx2d.fillStyle = bgHex;
    ctx2d.fillRect(0, 0, w, 24);
    ctx2d.fillStyle = accent;
    ctx2d.fillRect(0, 23, w, 1);

    ctx2d.font = "bold 9px ui-monospace, Menlo, monospace";
    ctx2d.fillStyle = accent;
    ctx2d.fillText(spec.name.toUpperCase(), 6, 10);

    const barNum = activeBar ? String(activeBar.barIndex + 1).padStart(3, "0") : "001";
    const phrase = activeBar ? activeBar.phraseShort : "A";
    ctx2d.fillStyle = "#eef1f6";
    ctx2d.fillText(`BAR ${barNum} · ${phrase}`, 76, 10);

    const bpm = synth.getEffectiveBpm(activeStyleId);
    ctx2d.fillStyle = "#f2c14e";
    ctx2d.fillText(`${bpm}BPM`, 164, 10);

    ctx2d.fillStyle = "#20e8f8";
    ctx2d.fillText(synth.getEchoMode().label.toUpperCase(), 208, 10);

    // Row 2 metadata strip inside header (y=12..22)
    ctx2d.font = "600 8px ui-monospace, Menlo, monospace";
    const chordStr = activeBar ? activeBar.chordLabel : "C";
    const arpStr = activeBar ? activeBar.arpName : "Pad Hold";
    ctx2d.fillStyle = "#34d399";
    ctx2d.fillText(`CHORD ${chordStr}`, 6, 20);
    ctx2d.fillStyle = "#cbd5e1";
    ctx2d.fillText(`ARP ${arpStr}`, 96, 20);
    ctx2d.fillStyle = "#98a2b3";
    ctx2d.fillText(`${TEMP_NAMES[tempIdx].toUpperCase()}`, 198, 20);

    // Piano Roll Area (y=26..154): Active Bar (x=6..162) + Next Bar Queued (x=166..250)
    const rollY = 28;
    const rollH = 112;
    const drmY = 144;
    const drmH = 22;

    const actX = 6;
    const actW = 152;
    const nxtX = 164;
    const nxtW = 86;

    // Active bar panel
    ctx2d.fillStyle = "#0b0f18";
    ctx2d.fillRect(actX, rollY, actW, rollH);
    ctx2d.fillStyle = "#101320";
    ctx2d.fillRect(actX, drmY, actW, drmH);

    // Queued next bar panel
    ctx2d.fillStyle = "#0a0d15";
    ctx2d.fillRect(nxtX, rollY, nxtW, rollH);
    ctx2d.fillStyle = "#0e111c";
    ctx2d.fillRect(nxtX, drmY, nxtW, drmH);

    // Labels for Active vs Next Bar
    ctx2d.font = "600 7px ui-monospace, Menlo, monospace";
    ctx2d.fillStyle = "rgba(255,255,255,0.45)";
    ctx2d.fillText("PLAYING · SPC700 (BAR N)", actX + 3, rollY + 8);
    ctx2d.fillStyle = targetStyleId !== activeStyleId ? "#f2c14e" : "rgba(52,211,153,0.7)";
    ctx2d.fillText(
      targetStyleId !== activeStyleId ? `MORPH → ${STYLE_INFO[targetStyleId].name.toUpperCase()}` : "READY · SUPERFX (N+1)",
      nxtX + 3,
      rollY + 8
    );

    // Octave guide lines (MIDI 48, 60, 72, 84)
    const midiMin = 39;
    const midiMax = 86;
    const midiToY = (m) => rollY + rollH - Math.round(((m - midiMin) / (midiMax - midiMin)) * (rollH - 12)) - 2;

    ctx2d.strokeStyle = "rgba(255,255,255,0.06)";
    ctx2d.lineWidth = 1;
    for (const refM of [48, 60, 72, 84]) {
      const y = midiToY(refM);
      ctx2d.beginPath();
      ctx2d.moveTo(actX, y);
      ctx2d.lineTo(actX + actW, y);
      ctx2d.moveTo(nxtX, y);
      ctx2d.lineTo(nxtX + nxtW, y);
      ctx2d.stroke();
    }

    // Helper to draw a decoded bar into a box
    function drawBarNotes(dec, x0, bw, accentCol, alphaMul) {
      if (!dec) return;
      const stepW = bw / 8;
      ctx2d.save();
      ctx2d.globalAlpha = alphaMul;

      // Vertical beat grid
      for (let s = 1; s < 8; s++) {
        ctx2d.fillStyle = s === 4 ? "rgba(255,255,255,0.12)" : "rgba(255,255,255,0.04)";
        ctx2d.fillRect(Math.round(x0 + s * stepW), rollY + 10, 1, rollH - 10);
      }

      let prevBass = null;
      let prevLead = null;

      for (let s = 0; s < 8; s++) {
        const sx = Math.round(x0 + s * stepW) + 1;
        const sw = Math.max(3, Math.round(stepW) - 2);

        // Chords / Arp (teal)
        const arp = dec.arpEvents[s];
        if (!arp.hold && arp.voiced.length > 0 && synth.isTrackAudible("chords")) {
          ctx2d.fillStyle = "#20b8c8";
          for (const vm of arp.voiced) {
            const cy = midiToY(vm);
            ctx2d.fillRect(sx, cy - 1, sw, 3);
          }
        }

        // Bass (warm gold)
        const bs = dec.bassSteps[s];
        if (synth.isTrackAudible("bass")) {
          if (bs.act === "note" && bs.midi !== null) {
            prevBass = bs.midi;
            const by = midiToY(bs.midi);
            ctx2d.fillStyle = "#f2c14e";
            ctx2d.fillRect(sx, by - 2, sw, 4);
          } else if (bs.act === "hold" && prevBass !== null) {
            const by = midiToY(prevBass);
            ctx2d.fillStyle = "#9c7b2c";
            ctx2d.fillRect(sx, by - 1, sw, 2);
          } else {
            prevBass = null;
          }
        }

        // Lead (style accent + crisp white core)
        const ld = dec.leadSteps[s];
        if (synth.isTrackAudible("lead")) {
          if (ld.act === "note" && ld.midi !== null) {
            prevLead = ld.midi;
            const ly = midiToY(ld.midi);
            ctx2d.fillStyle = accentCol;
            ctx2d.fillRect(sx, ly - 2, sw, 5);
            ctx2d.fillStyle = "#ffffff";
            ctx2d.fillRect(sx + 1, ly, Math.max(1, sw - 2), 1);
          } else if (ld.act === "hold" && prevLead !== null) {
            const ly = midiToY(prevLead);
            ctx2d.fillStyle = accentCol;
            ctx2d.globalAlpha = alphaMul * 0.6;
            ctx2d.fillRect(sx, ly - 1, sw, 3);
            ctx2d.globalAlpha = alphaMul;
          } else {
            prevLead = null;
          }
        }

        // Drums lane
        const dm = dec.drumSteps[s];
        if (dm && synth.isTrackAudible("drums")) {
          if (dm & 0x01) {
            ctx2d.fillStyle = "#f84858";
            ctx2d.fillRect(sx, drmY + 14, sw, 5);
          }
          if (dm & 0x02) {
            ctx2d.fillStyle = "#f2c14e";
            ctx2d.fillRect(sx, drmY + 8, sw, 4);
          }
          if (dm & 0x10) {
            ctx2d.fillStyle = "#c078ff";
            ctx2d.fillRect(sx, drmY + 8, sw, 4);
          }
          if (dm & (0x04 | 0x08)) {
            ctx2d.fillStyle = dm & 0x08 ? "#ffffff" : "#40d8f8";
            ctx2d.fillRect(sx, drmY + 2, sw, 4);
          }
        }
      }

      ctx2d.restore();
    }

    drawBarNotes(activeBar, actX, actW, accent, 1.0);
    if (nextBar) {
      drawBarNotes(nextBar, nxtX, nxtW, STYLE_INFO[nextBar.styleId].accent, 0.78);
    }

    // Borders around Active & Queued boxes
    ctx2d.strokeStyle = "rgba(255,255,255,0.14)";
    ctx2d.strokeRect(actX + 0.5, rollY + 0.5, actW - 1, rollH - 1);
    ctx2d.strokeRect(nxtX + 0.5, rollY + 0.5, nxtW - 1, rollH - 1);

    // Sweeping vertical playhead inside Active Bar
    let progress = 0;
    if (isPlaying && synth.ctx) {
      progress = (synth.ctx.currentTime - barStartTime) / Math.max(0.4, barDurationSec);
      progress = Math.max(0, Math.min(0.999, progress));
      // Mirror realistic SuperFX compose time (~0.92s) during Bar N
      sfxComposeFrac = Math.min(1, (synth.ctx.currentTime - barStartTime) / SUPERFX_BAR_SEC);
    } else {
      previewPhase = (previewPhase + dtSec * 0.22) % 1;
      progress = previewPhase;
      sfxComposeFrac = 1.0;
    }

    const playX = Math.round(actX + progress * actW);
    ctx2d.fillStyle = isPlaying ? "rgba(255,255,255,0.16)" : "rgba(242,193,78,0.10)";
    ctx2d.fillRect(playX - 2, rollY + 1, 5, rollH + drmH + 3);
    ctx2d.fillStyle = isPlaying ? "#ffffff" : "#f2c14e";
    ctx2d.fillRect(playX, rollY + 1, 1, rollH + drmH + 3);

    // Bottom Strip (y=170..218): 4-Channel VU Meters (left) + Live S-DSP Scope (right)
    const botY = 172;
    const botH = 46;
    ctx2d.fillStyle = "#0c101a";
    ctx2d.fillRect(6, botY, 118, botH);
    ctx2d.fillRect(130, botY, 120, botH);
    ctx2d.strokeStyle = "rgba(255,255,255,0.1)";
    ctx2d.strokeRect(6.5, botY + 0.5, 117, botH - 1);
    ctx2d.strokeRect(130.5, botY + 0.5, 119, botH - 1);

    const vuList = [
      { key: "lead", lbl: "LD", col: accent },
      { key: "chords", lbl: "CH", col: "#20e8f8" },
      { key: "bass", lbl: "BS", col: "#f2c14e" },
      { key: "drums", lbl: "DR", col: "#fb7185" },
    ];
    ctx2d.font = "600 7px ui-monospace, Menlo, monospace";
    vuList.forEach((v, i) => {
      const y = botY + 6 + i * 10;
      const lvl = isPlaying
        ? synth.vu[v.key]
        : (0.14 + 0.12 * Math.sin(previewPhase * Math.PI * 4 + i * 1.4));
      ctx2d.fillStyle = "#98a2b3";
      ctx2d.fillText(v.lbl, 11, y + 6);
      ctx2d.fillStyle = "rgba(255,255,255,0.06)";
      ctx2d.fillRect(26, y, 92, 6);
      ctx2d.fillStyle = synth.isTrackAudible(v.key) ? v.col : "#3b4254";
      ctx2d.fillRect(26, y, Math.round(92 * Math.min(1, lvl)), 6);
    });

    // Live S-DSP Oscilloscope
    synth.getWaveformBytes(waveBuf);
    ctx2d.fillStyle = "rgba(255,255,255,0.35)";
    ctx2d.fillText(isPlaying ? "S-DSP 32kHz OUT" : "PRESS PLAY FOR AUDIO", 136, botY + 9);

    ctx2d.strokeStyle = accent;
    ctx2d.lineWidth = 1.25;
    ctx2d.beginPath();
    for (let i = 0; i < waveBuf.length; i++) {
      const x = 134 + (i / (waveBuf.length - 1)) * 112;
      const raw = isPlaying
        ? (waveBuf[i] - 128) / 128
        : Math.sin(i * 0.24 + previewPhase * Math.PI * 6) * 0.22;
      const y = botY + 29 + raw * 14;
      if (i === 0) ctx2d.moveTo(x, y);
      else ctx2d.lineTo(x, y);
    }
    ctx2d.stroke();
  }

  function updateLiveTelemetry(dtSec) {
    synth.decayMeters(dtSec);
    ipcFlash = Math.max(0, ipcFlash - dtSec * 2.4);

    // Update 4-track mixer VU bars
    for (const k of ["lead", "chords", "bass", "drums"]) {
      const el = vuEls[k];
      if (!el) continue;
      const v = isPlaying ? synth.vu[k] : 0.06;
      el.style.width = `${Math.round(Math.min(1, v) * 100)}%`;
    }

    // Update 3-CPU concurrency gauges
    const pct1 = Math.round(sfxComposeFrac * 100);
    cpu1Bar.style.width = `${pct1}%`;
    const nextNum = nextBar ? nextBar.barIndex + 1 : 2;
    if (pct1 < 98 && isPlaying) {
      const tokDone = Math.max(1, Math.min(24, Math.round(sfxComposeFrac * 24)));
      cpu1Status.textContent = `Composing Bar ${nextNum} (${tokDone}/24)`;
      cpu1Sub.textContent = `Running 1.58-bit MinGRU in Bank $41 → Cart SRAM $70:0100`;
    } else {
      cpu1Status.textContent = `Bar ${nextNum} Ready · ~0.92s`;
      cpu1Sub.textContent = `Idle headroom waiting for next downbeat (zero stalls)`;
    }

    const cpu2Pct = ipcFlash > 0.1 ? 82 : isPlaying ? 30 : 18;
    cpu2Bar.style.width = `${cpu2Pct}%`;
    cpu2Status.textContent = ipcFlash > 0.1
      ? `Streaming 24 B → $2140–$43`
      : `60 FPS HUD · $2140–$43 Ready`;

    // Update 8 Sony S-DSP Voice LEDs
    voiceLeds.forEach((led, idx) => {
      led.classList.toggle("is-on", isPlaying && synth.activeVoices[idx]);
    });
  }

  // ---- Animation Loop ----
  let lastFrame = performance.now();
  function rafLoop(now) {
    const dtSec = Math.min(0.1, (now - lastFrame) / 1000);
    lastFrame = now;
    updateLiveTelemetry(dtSec);
    drawTrackerCanvas(dtSec);
    explainer.tick(dtSec);
    requestAnimationFrame(rafLoop);
  }

  // ---- Wire Interactive Events ----
  playBtn.addEventListener("click", togglePlayback);

  styleBar.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-style-id]");
    if (!btn) return;
    requestStyleMorph(Number(btn.dataset.styleId));
  });

  // Track Mute / Solo buttons
  document.getElementById("track-mixer").addEventListener("click", (e) => {
    const mBtn = e.target.closest("[data-mute]");
    if (mBtn) {
      const tr = mBtn.dataset.mute;
      const next = !synth.muted[tr];
      synth.setTrackMute(tr, next);
      mBtn.classList.toggle("active", next);
      mBtn.setAttribute("aria-pressed", String(next));
      return;
    }
    const sBtn = e.target.closest("[data-solo]");
    if (sBtn) {
      const tr = sBtn.dataset.solo;
      const next = !synth.solo[tr];
      synth.setTrackSolo(tr, next);
      sBtn.classList.toggle("active", next);
      sBtn.setAttribute("aria-pressed", String(next));
    }
  });

  // Temperature selector
  tempSelector.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-temp]");
    if (!btn) return;
    tempIdx = Number(btn.dataset.temp);
    if (!isPlaying) {
      nextBar = composeOneBar(targetStyleId);
    }
    syncUiState();
  });

  // Echo selector
  echoSelector.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-echo]");
    if (!btn) return;
    synth.setEchoMode(btn.dataset.echo);
    syncUiState();
  });

  // Key transposer
  keySelect.addEventListener("change", () => {
    transposeIdx = Number(keySelect.value);
    synth.setTranspose(TRANSPOSE_KEYS[transposeIdx].semitones);
    syncUiState();
  });

  // Tempo override slider + Auto button
  tempoSlider.addEventListener("input", () => {
    const v = Number(tempoSlider.value);
    synth.setTempoOverride(v);
    syncUiState();
  });

  bpmAutoBtn.addEventListener("click", () => {
    synth.setTempoOverride(null);
    syncUiState();
  });

  // Scanlines toggle
  crtToggle.addEventListener("click", () => {
    const on = !viewportFrame.classList.contains("crt-on");
    viewportFrame.classList.toggle("crt-on", on);
    crtToggle.setAttribute("aria-pressed", String(on));
  });

  // New Motif
  function triggerNewMotif() {
    primeInitialBars(true);
    if (isPlaying && synth.ctx) {
      currentStep = 0;
      barStartTime = synth.ctx.currentTime + 0.04;
      nextStepTime = barStartTime;
    }
  }
  document.getElementById("btn-new-motif").addEventListener("click", triggerNewMotif);

  // Export Session WAV
  document.getElementById("btn-export-wav").addEventListener("click", () => {
    if (!sessionHistory.length) return;
    const blob = renderSessionToWavBlob(
      model,
      sessionHistory,
      TRANSPOSE_KEYS[transposeIdx].semitones,
      synth.echoModeId
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `snes_ai_music_${STYLE_INFO[activeStyleId].name.toLowerCase()}_${sessionHistory.length}bars.wav`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  });

  // SNES Gamepad bindings
  let muteCycleIdx = 0;
  function cycleMutePreset() {
    muteCycleIdx = (muteCycleIdx + 1) % 4;
    const presets = [
      { lead: false, chords: false, bass: false, drums: false },
      { lead: true, chords: false, bass: false, drums: false },
      { lead: false, chords: false, bass: false, drums: true },
      { lead: false, chords: false, bass: true, drums: false },
    ];
    const p = presets[muteCycleIdx];
    for (const tr of ["lead", "chords", "bass", "drums"]) {
      synth.setTrackMute(tr, p[tr]);
      const btn = document.querySelector(`[data-mute="${tr}"]`);
      if (btn) {
        btn.classList.toggle("active", p[tr]);
        btn.setAttribute("aria-pressed", String(p[tr]));
      }
    }
  }

  function cycleEchoMode() {
    const ids = ECHO_MODES.map((m) => m.id);
    const next = ids[(ids.indexOf(synth.echoModeId) + 1) % ids.length];
    synth.setEchoMode(next);
    syncUiState();
  }

  function cycleTransposeKey() {
    transposeIdx = (transposeIdx + 1) % TRANSPOSE_KEYS.length;
    synth.setTranspose(TRANSPOSE_KEYS[transposeIdx].semitones);
    syncUiState();
  }

  function resetDefaults() {
    synth.setTempoOverride(null);
    transposeIdx = 0;
    synth.setTranspose(0);
    synth.setEchoMode("hall");
    for (const tr of ["lead", "chords", "bass", "drums"]) {
      synth.setTrackMute(tr, false);
      synth.setTrackSolo(tr, false);
    }
    document.querySelectorAll(".ms-btn").forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-pressed", "false");
    });
    syncUiState();
  }

  document.getElementById("pad-l")?.addEventListener("click", () => requestStyleMorph(targetStyleId - 1));
  document.getElementById("pad-r")?.addEventListener("click", () => requestStyleMorph(targetStyleId + 1));
  document.getElementById("pad-up")?.addEventListener("click", () => {
    tempIdx = Math.min(3, tempIdx + 1);
    syncUiState();
  });
  document.getElementById("pad-down")?.addEventListener("click", () => {
    tempIdx = Math.max(0, tempIdx - 1);
    syncUiState();
  });
  document.getElementById("pad-left")?.addEventListener("click", () => {
    const cur = synth.getEffectiveBpm(activeStyleId);
    synth.setTempoOverride(Math.max(80, cur - 6));
    syncUiState();
  });
  document.getElementById("pad-right")?.addEventListener("click", () => {
    const cur = synth.getEffectiveBpm(activeStyleId);
    synth.setTempoOverride(Math.min(160, cur + 6));
    syncUiState();
  });
  document.getElementById("pad-select")?.addEventListener("click", cycleTransposeKey);
  document.getElementById("pad-start")?.addEventListener("click", togglePlayback);
  document.getElementById("pad-a")?.addEventListener("click", triggerNewMotif);
  document.getElementById("pad-b")?.addEventListener("click", resetDefaults);
  document.getElementById("pad-x")?.addEventListener("click", cycleEchoMode);
  document.getElementById("pad-y")?.addEventListener("click", cycleMutePreset);

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlayback();
    } else if (e.key >= "1" && e.key <= "8") {
      requestStyleMorph(Number(e.key) - 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      tempIdx = Math.min(3, tempIdx + 1);
      syncUiState();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      tempIdx = Math.max(0, tempIdx - 1);
      syncUiState();
    } else if (e.key === "a" || e.key === "A") {
      triggerNewMotif();
    } else if (e.key === "x" || e.key === "X") {
      cycleEchoMode();
    } else if (e.key === "y" || e.key === "Y") {
      cycleMutePreset();
    } else if (e.key === "k" || e.key === "K") {
      cycleTransposeKey();
    }
  });

  // [ Visual Pipeline | Inside the Assembly ] tabs
  const archTabs = Array.from(document.querySelectorAll("[data-arch-tab]"));
  const panelVisual = document.getElementById("arch-panel-visual");
  const panelAsm = document.getElementById("arch-panel-assembly");
  archTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const which = tab.dataset.archTab;
      archTabs.forEach((t) => {
        const active = t === tab;
        t.classList.toggle("active", active);
        t.setAttribute("aria-selected", String(active));
      });
      const showVisual = which === "visual";
      panelVisual.hidden = !showVisual;
      panelVisual.classList.toggle("is-active", showVisual);
      panelAsm.hidden = showVisual;
      panelAsm.classList.toggle("is-active", !showVisual);
      if (!showVisual) codeTour.setVisible(true);
      else explainer.redraw();
    });
  });

  // Compose Bar 1 & Bar 2 immediately on load so viewport & hidden state look alive right away
  primeInitialBars(false);
  if (loadingOverlay) loadingOverlay.classList.add("hidden");
  requestAnimationFrame(rafLoop);
}

boot();
