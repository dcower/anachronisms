/**
 * Authentic 8-Voice Sony S-DSP Web Audio Chiptracker for WRONG DECADE's
 * 10.7 KB Chip BRR Soundfont (`spc_brr_data.bin`, 18 instruments).
 *
 * Voices:
 *   V0 Lead      (SRCN 0..9, PWM/Arcade/Saw/LSD/Tri banks, 4xy vib, 3xx slide, ECx cut, E9x retrig)
 *   V1 Echo/Oct  (3-row fake echo @ -6 dB pan R, or +12 octave double / counter melody)
 *   V2 0xy Arp   (SRCN 1 PULSE_12, 60 Hz chord arpeggiator pan L, kick sidechain)
 *   V3 Bass      (SRCN 11 SLAP_BASS loop, SRCN 8 SAW_64, or SRCN 10 SINE_64, kick sidechain)
 *   V4 Kick      (SRCN 12 KICK_909)
 *   V5 Snare     (SRCN 13 SNARE_SNAP + crisp HP noise)
 *   V6 Hats      (Hardware HP noise / SRCN 17 OPEN_HAT)
 *   V7 FX        (SRCN 14 CRASH_CYM, SRCN 15 TOM_SWEEP, SRCN 16 KEY_STAB, noise riser)
 */

import {
  decodeBrr,
  DRUM_K,
  DRUM_S,
  DRUM_CH,
  DRUM_OH,
  DRUM_CR,
  DRUM_TH,
  DRUM_TM,
  DRUM_TL,
} from "./chip_engine.js";

const SDSP_SAMPLE_RATE = 32000;
const TRACK_KEYS = ["lead", "echo", "arp", "bass", "drums"];

export const ECHO_PRESETS = {
  slapback: { label: "Slapback", delayL: 0.096, delayR: 0.112, fb: 0.24, wet: 0.28, lpHz: 4200 },
  deep:     { label: "Deep",     delayL: 0.144, delayR: 0.176, fb: 0.44, wet: 0.42, lpHz: 3000 },
  dry:      { label: "Dry",      delayL: 0.096, delayR: 0.096, fb: 0.0,  wet: 0.0,  lpHz: 5000 },
};

function midiToHz(midi) {
  return 440.0 * Math.pow(2.0, (midi - 69.0) / 12.0);
}

/**
 * Load & decode the real 10.7 KB Sony S-DSP BRR chip soundfont.
 */
export async function loadChipSoundfont(
  binUrl = "../spc/out/spc_brr_data.bin",
  metaUrl = "../spc/out/spc_soundfont_meta.json"
) {
  const [binResp, metaResp] = await Promise.all([fetch(binUrl), fetch(metaUrl)]);
  if (!binResp.ok) throw new Error(`Failed to fetch spc_brr_data.bin (HTTP ${binResp.status})`);
  if (!metaResp.ok) throw new Error(`Failed to fetch spc_soundfont_meta.json (HTTP ${metaResp.status})`);

  const [binBuf, meta] = await Promise.all([binResp.arrayBuffer(), metaResp.json()]);
  const u8 = new Uint8Array(binBuf);

  const instruments = meta.instruments.map((inst) => {
    const startOff = inst.aram_start - meta.aram_brr;
    const endOff = startOff + inst.brr_bytes;
    const pcm16 = decodeBrr(u8, startOff, endOff);
    const pcmFloat = new Float32Array(pcm16.length);
    let sum = 0;
    for (let i = 0; i < pcm16.length; i++) {
      const v = pcm16[i] / 16384.0;
      pcmFloat[i] = v;
      sum += v;
    }
    const mean = pcm16.length > 0 ? sum / pcm16.length : 0;
    if (mean !== 0) {
      for (let i = 0; i < pcmFloat.length; i++) {
        pcmFloat[i] -= mean;
      }
    }

    let nativeHz = 500.0;
    let baseRate = 1.0;
    if (inst.samples === 32) {
      nativeHz = 1000.0;
    } else if (inst.samples === 64 || inst.loop_sample === 576) {
      nativeHz = 500.0;
    } else {
      // One-shots (drums & chord stab)
      if (inst.srcn === 14) baseRate = 0.5;       // CRASH_CYM 16 kHz
      else if (inst.srcn === 16) baseRate = 0.75; // KEY_STAB 24 kHz
      else if (inst.srcn === 17) baseRate = 0.75; // OPEN_HAT 24 kHz
      else baseRate = 1.0;                        // 32 kHz
    }

    return {
      ...inst,
      pcmFloat,
      nativeHz,
      baseRate,
    };
  });

  return {
    meta,
    bytes: u8.byteLength,
    instruments,
  };
}

function createAudioBuffers(ctx, soundfont) {
  return soundfont.instruments.map((inst) => {
    const buf = ctx.createBuffer(1, inst.pcmFloat.length, SDSP_SAMPLE_RATE);
    buf.getChannelData(0).set(inst.pcmFloat);
    return buf;
  });
}

function createNoiseBuffer(ctx, durationSec = 1.0) {
  const len = Math.floor(ctx.sampleRate * durationSec);
  const buf = ctx.createBuffer(1, len, ctx.sampleRate);
  const data = buf.getChannelData(0);
  // Crisp 15-bit LFSR-like metallic chip noise
  let lfsr = 0x7fff;
  for (let i = 0; i < len; i++) {
    const bit = (lfsr ^ (lfsr >> 1)) & 1;
    lfsr = (lfsr >> 1) | (bit << 14);
    data[i] = bit ? 0.85 : -0.85;
  }
  return buf;
}

function createStereoPanner(ctx, pan) {
  if (typeof ctx.createStereoPanner === "function") {
    const p = ctx.createStereoPanner();
    p.pan.value = Math.max(-1, Math.min(1, pan));
    return p;
  }
  const g = ctx.createGain();
  return g;
}

function buildAudioGraph(ctx, echoModeId = "slapback", destination = ctx.destination) {
  const echoCfg = ECHO_PRESETS[echoModeId] || ECHO_PRESETS.slapback;

  const gaussianLp = ctx.createBiquadFilter();
  gaussianLp.type = "lowpass";
  gaussianLp.frequency.value = 11500;
  gaussianLp.Q.value = 0.55;

  // Strip sub-audible rumble that makes small phone speakers rattle/clip
  const subHp = ctx.createBiquadFilter();
  subHp.type = "highpass";
  subHp.frequency.value = 48;
  subHp.Q.value = 0.7;

  const compressor = ctx.createDynamicsCompressor();
  compressor.threshold.value = -8;
  compressor.knee.value = 16;
  compressor.ratio.value = 2.5;
  compressor.attack.value = 0.004;
  compressor.release.value = 0.14;

  const masterGain = ctx.createGain();
  masterGain.gain.value = 0.62;

  gaussianLp.connect(subHp);
  subHp.connect(compressor);
  compressor.connect(masterGain);

  let analyser = null;
  if (typeof ctx.createAnalyser === "function" && destination === ctx.destination) {
    analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    analyser.smoothingTimeConstant = 0.6;
    masterGain.connect(analyser);
    analyser.connect(destination);
  } else {
    masterGain.connect(destination);
  }

  // Stereo S-DSP FIR echo loop
  const echoSend = ctx.createGain();
  echoSend.gain.value = 1.0;

  const delayL = ctx.createDelay(0.4);
  const delayR = ctx.createDelay(0.4);
  delayL.delayTime.value = echoCfg.delayL;
  delayR.delayTime.value = echoCfg.delayR;

  const firL = ctx.createBiquadFilter();
  const firR = ctx.createBiquadFilter();
  firL.type = "lowpass";
  firR.type = "lowpass";
  firL.frequency.value = echoCfg.lpHz;
  firR.frequency.value = echoCfg.lpHz;

  const fbL = ctx.createGain();
  const fbR = ctx.createGain();
  fbL.gain.value = echoCfg.fb;
  fbR.gain.value = echoCfg.fb;

  const echoReturn = ctx.createGain();
  echoReturn.gain.value = echoCfg.wet;

  const merger = ctx.createChannelMerger(2);
  echoSend.connect(delayL);
  echoSend.connect(delayR);
  delayL.connect(firL);
  delayR.connect(firR);
  firL.connect(fbR); // subtle cross-feed stereo bounce
  firR.connect(fbL);
  fbL.connect(delayL);
  fbR.connect(delayR);
  firL.connect(merger, 0, 0);
  firR.connect(merger, 0, 1);
  merger.connect(echoReturn);
  echoReturn.connect(gaussianLp);

  const trackGains = {};
  for (const k of TRACK_KEYS) {
    const g = ctx.createGain();
    g.gain.value = 1.0;
    trackGains[k] = g;
    if (k === "arp") {
      // Dedicated 220 Hz high-pass keeps rapid 60 Hz arps mud-free above bass without stripping C4–F4 roots
      const arpHp = ctx.createBiquadFilter();
      arpHp.type = "highpass";
      arpHp.frequency.value = 220;
      arpHp.Q.value = 0.7;
      g.connect(arpHp);
      arpHp.connect(gaussianLp);
    } else {
      g.connect(gaussianLp);
    }
  }

  // Reusable stereo bus panners (avoids allocating a StereoPannerNode per note)
  const makeBusPan = (trackKey, panVal) => {
    const p = createStereoPanner(ctx, panVal);
    p.connect(trackGains[trackKey]);
    return p;
  };
  const panBuses = {
    lead: { lead: makeBusPan("lead", 0.14), center: makeBusPan("lead", 0.0) },
    echo: { right: makeBusPan("echo", 0.48) },
    arp: { left: makeBusPan("arp", -0.38) },
    bass: { center: makeBusPan("bass", 0.0) },
    drums: {
      center: makeBusPan("drums", 0.0),
      left: makeBusPan("drums", -0.32),
      right: makeBusPan("drums", 0.32),
    },
  };

  return {
    gaussianLp,
    subHp,
    compressor,
    masterGain,
    analyser,
    echoSend,
    echoReturn,
    delayL,
    delayR,
    firL,
    firR,
    fbL,
    fbR,
    trackGains,
    panBuses,
  };
}

function leadSrcnForBank(bank, stepCount) {
  if (bank === "pwm1975") {
    const seq = [2, 3, 4, 5, 6, 5, 4, 3];
    return seq[stepCount % seq.length];
  }
  if (bank === "arcade1994") {
    return stepCount % 2 === 0 ? 3 : 5;
  }
  if (bank === "saw2029") {
    return 8; // SAW_64
  }
  if (bank === "lsd") {
    const seq = [0, 2, 5, 7, 4, 1, 6, 3];
    return seq[stepCount % seq.length];
  }
  if (bank === "velvet") {
    return 9; // TRI_64
  }
  return 3; // PULSE_25
}

/**
 * Helper to read note duration (in rows) inside a 16-row melody bar.
 */
function measureNoteDurRows(leadRows, startRow) {
  let d = 1;
  while (startRow + d < 16 && leadRows[(startRow + d) * 2] === 0x00) {
    d++;
  }
  return d;
}

/**
 * Core single-row scheduler used identically by real-time Web Audio & Offline WAV export.
 */
function scheduleRowOnGraph(state, phrase, barIdx, rowIdx, time, rowDurSec, opts) {
  const { ctx, graph, buffers, soundfont, noiseBuf, echoQueue } = state;
  const bar = phrase.bars[barIdx];
  const userTrans = opts.transposeSemitones || 0;
  const totalTrans = (bar.trans || 0) + userTrans;
  const bank = opts.synthBank && opts.synthBank !== "auto" ? opts.synthBank : phrase.bank;
  const tickSec = rowDurSec / 6.0;

  // Dynamic lowpass sweep for breakdown bars
  const targetLp = bar.lowpass ? 1650 : 11500;
  graph.gaussianLp.frequency.setTargetAtTime(targetLp, time, 0.08);

  const dm = bar.drumsEn && !bar.finalStab && !(bar.dropB4 && rowIdx >= 12) && !(bar.restR15 && rowIdx === 15)
    ? (bar.drumRows[rowIdx] | (bar.dblHats && !(bar.drumRows[rowIdx] & DRUM_S) ? DRUM_CH : 0))
    : 0;
  const isKick = Boolean(dm & DRUM_K);
  const hasSnare = Boolean(dm & DRUM_S);
  const duck = isKick ? 0.66 : 1.0;

  const getPanBus = (trackKey, slot) => {
    const group = graph.panBuses[trackKey];
    return group[slot] || group.center || graph.trackGains[trackKey];
  };

  const chokeVoice = (voiceRef, atTime) => {
    if (!voiceRef || voiceRef.endTime <= atTime + 0.002) return;
    try {
      if (typeof voiceRef.gain.gain.cancelAndHoldAtTime === "function") {
        voiceRef.gain.gain.cancelAndHoldAtTime(atTime);
      } else {
        voiceRef.gain.gain.cancelScheduledValues(atTime);
      }
      voiceRef.gain.gain.linearRampToValueAtTime(0.0001, atTime + 0.008);
      voiceRef.src.stop(atTime + 0.010);
    } catch (_) {
      // Ignore if already stopped
    }
  };

  const playPitchedVoice = (
    trackKey,
    srcn,
    midi,
    startTime,
    durSec,
    amp,
    panSlot,
    echoSendAmt,
    optsV = {}
  ) => {
    const inst = soundfont.instruments[srcn];
    const buf = buffers[srcn];
    if (!inst || !buf || midi < 24 || midi > 112) return null;

    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.loop = Boolean(inst.loop);
    if (inst.loop) {
      src.loopStart = (inst.loop_sample || 0) / SDSP_SAMPLE_RATE;
      src.loopEnd = inst.samples / SDSP_SAMPLE_RATE;
    }

    const freq = midiToHz(midi);
    const rate = freq / inst.nativeHz;

    if (optsV.rateSteps && optsV.rateSteps.length > 0) {
      for (const st of optsV.rateSteps) {
        src.playbackRate.setValueAtTime(st.rate, st.time);
      }
    } else if (optsV.slideFromMidi && optsV.slideFromMidi !== midi) {
      const fromRate = midiToHz(optsV.slideFromMidi) / inst.nativeHz;
      src.playbackRate.setValueAtTime(fromRate, startTime);
      src.playbackRate.exponentialRampToValueAtTime(rate, startTime + Math.min(0.08, durSec * 0.7));
    } else {
      src.playbackRate.setValueAtTime(rate, startTime);
    }

    let lfo = null;
    if (optsV.vibDepthSemi && optsV.vibDepthSemi > 0 && durSec > 0.08) {
      const lfoGain = ctx.createGain();
      const vibAmp = rate * (Math.pow(2, optsV.vibDepthSemi / 12) - 1.0);
      const delay = optsV.vibDelaySec || 0.0;
      lfoGain.gain.setValueAtTime(0.0, startTime);
      if (delay > 0) {
        lfoGain.gain.setValueAtTime(0.0, startTime + delay);
        lfoGain.gain.linearRampToValueAtTime(vibAmp, startTime + delay + 0.08);
      } else {
        lfoGain.gain.linearRampToValueAtTime(vibAmp, startTime + 0.04);
      }
      lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 6.0;
      lfo.connect(lfoGain);
      lfoGain.connect(src.playbackRate);
      lfo.start(startTime);
      lfo.stop(startTime + durSec + 0.012);
    }

    const gain = ctx.createGain();
    const atk = optsV.attackSec ?? 0.004;
    const peak = Math.max(0.001, amp);
    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.linearRampToValueAtTime(peak, startTime + atk);

    if (optsV.retrigCount && optsV.retrigCount > 1) {
      const stepT = durSec / optsV.retrigCount;
      for (let r = 1; r < optsV.retrigCount; r++) {
        const rt = startTime + r * stepT;
        gain.gain.setValueAtTime(peak * 0.18, rt);
        gain.gain.linearRampToValueAtTime(peak, rt + 0.006);
      }
    }

    const safeDur = Math.max(0.012, durSec);
    const relEnd = startTime + safeDur;
    const relStart = Math.min(relEnd - 0.002, Math.max(startTime + atk + 0.001, relEnd - 0.006));
    const decayTarget = optsV.pluck ? Math.max(0.001, peak * 0.35) : peak * 0.85;
    gain.gain.linearRampToValueAtTime(decayTarget, relStart);
    gain.gain.exponentialRampToValueAtTime(0.0001, relEnd);

    const panBus = getPanBus(trackKey, panSlot);
    src.connect(gain);
    gain.connect(panBus);

    if (echoSendAmt > 0.01) {
      const send = ctx.createGain();
      send.gain.value = echoSendAmt;
      gain.connect(send);
      send.connect(graph.echoSend);
    }

    src.start(startTime);
    src.stop(relEnd + 0.008);
    return { src, gain, endTime: relEnd };
  };

  const playOneShot = (srcn, startTime, amp, panSlot, rateMul = 1.0, echoSendAmt = 0.0) => {
    const inst = soundfont.instruments[srcn];
    const buf = buffers[srcn];
    if (!inst || !buf) return;
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.playbackRate.value = inst.baseRate * rateMul;

    const gain = ctx.createGain();
    gain.gain.setValueAtTime(amp, startTime);

    const panBus = getPanBus("drums", panSlot);
    src.connect(gain);
    gain.connect(panBus);

    if (echoSendAmt > 0.01) {
      const send = ctx.createGain();
      send.gain.value = echoSendAmt;
      gain.connect(send);
      send.connect(graph.echoSend);
    }
    src.start(startTime);
  };

  const playNoiseHit = (startTime, durSec, amp, panSlot, hpHz = 4500, echoSendAmt = 0.0) => {
    const src = ctx.createBufferSource();
    src.buffer = noiseBuf;
    const flt = ctx.createBiquadFilter();
    flt.type = "highpass";
    flt.frequency.value = hpHz;

    const gain = ctx.createGain();
    const peak = Math.max(0.001, amp);
    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.linearRampToValueAtTime(peak, startTime + 0.0015);
    gain.gain.exponentialRampToValueAtTime(0.0001, startTime + Math.max(0.008, durSec));

    const panBus = getPanBus("drums", panSlot);
    src.connect(flt);
    flt.connect(gain);
    gain.connect(panBus);

    if (echoSendAmt > 0.01) {
      const send = ctx.createGain();
      send.gain.value = echoSendAmt;
      gain.connect(send);
      send.connect(graph.echoSend);
    }
    src.start(startTime, (rowIdx * 0.07) % 0.5, durSec + 0.01);
  };

  // Activity record for live visualizers
  const hits = { v0: 0, v1: 0, v2: 0, v3: 0, v4: 0, v5: 0, v6: 0, v7: 0, leadMidi: 0 };

  // ---------------------------------------------------------------------------
  // V0: Lead Melody + V1: 3-Row Fake Echo / Octave Double / Counter
  // ---------------------------------------------------------------------------
  if (bar.leadEn && !bar.finalStab) {
    const n = bar.leadRows[rowIdx * 2];
    const fx = bar.leadRows[rowIdx * 2 + 1];
    if (n >= 0x20) {
      const durRows = measureNoteDurRows(bar.leadRows, rowIdx);
      let durSec = durRows * rowDurSec;
      const midi = n + totalTrans;
      const leadSrcn = leadSrcnForBank(bank, state.stepCounter++);
      const optsV = { attackSec: 0.004, pluck: false };

      if ((fx & 0xf0) === 0xe0) {
        // ECx note cut (proportional for CHQ2 so long notes don't leave dead silence)
        if (bar.chq2ArpMode !== undefined) {
          durSec = Math.max(tickSec * 2.5, durSec * 0.52);
        } else {
          const cutTicks = fx & 0x0f;
          durSec = Math.min(durSec, Math.max(tickSec * 1.5, cutTicks * tickSec));
        }
      } else if ((fx & 0xf0) === 0x40) {
        // 4xy immediate vibrato
        const depth = fx & 0x0f;
        optsV.vibDepthSemi = 0.07 * depth;
        optsV.vibDelaySec = 0.0;
      } else if ((fx & 0xf0) === 0x30) {
        // 3xx tone portamento
        optsV.slideFromMidi = state.lastLeadMidi || midi;
      } else if ((fx & 0xf0) === 0x90) {
        // E9x retrigger sparkle
        optsV.retrigCount = Math.max(2, Math.round(6 / Math.max(1, fx & 0x0f)));
      } else if (durRows >= 4) {
        // Automatic delayed vibrato on sustained lead notes
        optsV.vibDepthSemi = 0.22;
        optsV.vibDelaySec = Math.min(0.14, durSec * 0.3);
      }

      const leadAmp = bank === "saw2029" ? 0.16 : bank === "velvet" ? 0.19 : 0.175;
      chokeVoice(state.activeLead, time);
      state.activeLead = playPitchedVoice("lead", leadSrcn, midi, time, durSec, leadAmp, "lead", bar.halfTime ? 0.55 : 0.30, optsV);
      state.lastLeadMidi = midi;
      hits.v0 = 1.0;
      hits.leadMidi = midi;

      if (bar.echoEn && !bar.octDbl && !bar.counterRows) {
        echoQueue.push({
          delayRows: 3,
          midi,
          durSec: Math.min(durSec, 0.45),
          srcn: leadSrcn,
          amp: leadAmp * 0.48,
        });
      }

      if (bar.octDbl && !bar.counterRows) {
        const octMidi = Math.min(104, midi + 12);
        playPitchedVoice("echo", leadSrcn === 8 ? 8 : 3, octMidi, time, durSec, leadAmp * 0.42, "right", 0.24, optsV);
        hits.v1 = 0.85;
      }
    }
  }

  // Drain 3-row fake echo queue
  for (let i = echoQueue.length - 1; i >= 0; i--) {
    echoQueue[i].delayRows -= 1;
    if (echoQueue[i].delayRows <= 0) {
      const ev = echoQueue.splice(i, 1)[0];
      playPitchedVoice("echo", ev.srcn, ev.midi, time, ev.durSec, ev.amp, "right", 0.35, { attackSec: 0.006 });
      hits.v1 = Math.max(hits.v1, 0.65);
    }
  }

  // Optional Counter-melody / Learned Harmony on V1
  if (bar.counterRows) {
    const cn = bar.counterRows[rowIdx * 2];
    const cfx = bar.counterRows[rowIdx * 2 + 1];
    if (cn >= 0x20) {
      const cd = measureNoteDurRows(bar.counterRows, rowIdx);
      let cDurSec = cd * rowDurSec;
      const cmidi = cn + totalTrans;
      const cOpts = {
        attackSec: 0.006,
        vibDepthSemi: cd >= 4 ? 0.18 : 0,
        vibDelaySec: 0.1,
      };
      if ((cfx & 0xf0) === 0xe0) {
        if (bar.chq2ArpMode !== undefined) {
          cDurSec = Math.max(tickSec * 2.5, cDurSec * 0.52);
        } else {
          cDurSec = Math.min(cDurSec, Math.max(tickSec * 1.5, (cfx & 0x0f) * tickSec));
        }
      } else if ((cfx & 0xf0) === 0x40) {
        cOpts.vibDepthSemi = 0.07 * (cfx & 0x0f);
        cOpts.vibDelaySec = 0.0;
      } else if ((cfx & 0xf0) === 0x30) {
        cOpts.slideFromMidi = state.lastCounterMidi || cmidi;
      } else if ((cfx & 0xf0) === 0x90) {
        cOpts.retrigCount = Math.max(2, Math.round(6 / Math.max(1, cfx & 0x0f)));
      }
      const cSrcn = bank === "saw2029" ? 8 : bank === "velvet" ? 9 : 5;
      const cAmp = bar.chq2ArpMode !== undefined ? 0.135 * duck : 0.14;
      chokeVoice(state.activeCounter, time);
      state.activeCounter = playPitchedVoice("echo", cSrcn, cmidi, time, cDurSec, cAmp, "right", 0.30, cOpts);
      state.lastCounterMidi = cmidi;
      hits.v1 = 0.9;
    }
  }

  // ---------------------------------------------------------------------------
  // V2: Arpeggiator (60 Hz 0xy trill for SNES/CHQ1; 8-mode melodic+trill for CHQ2)
  // ---------------------------------------------------------------------------
  if (bar.arpEn && !bar.finalStab && !(bar.dropB4 && rowIdx >= 12) && !(bar.restR15 && rowIdx === 15)) {
    const chq2Mode = bar.chq2ArpMode;
    let rootM = bar.chord.arpRoot + totalTrans + (bar.arpOct || 0);
    if (rootM < 60) rootM += 12; // Lift low chords into clean chime register so 60 Hz stepping never gargles
    const arpDuck = isKick ? 0.82 : 1.0;
    const arpSrcn = bank === "velvet" ? 9 : 1; // Bright nasal PULSE_12 (authentic C64/SNES arp)
    const arpInst = soundfont.instruments[arpSrcn];

    if (chq2Mode !== undefined) {
      if (chq2Mode === 0) {
        // OFF
      } else if (chq2Mode === 1 || chq2Mode === 2) {
        // Classic 60 Hz chord trill (16th or 8th)
        const skip = chq2Mode === 2 && (rowIdx % 2 === 1);
        if (!skip && arpInst) {
          const ivs = bar.chord.intervals && bar.chord.intervals.length >= 2 ? bar.chord.intervals : [0, 3, 7];
          const durTicks = chq2Mode === 1 ? 5 : 6;
          const rateSteps = [];
          for (let tk = 0; tk < durTicks; tk++) {
            const semi = ivs[tk % Math.min(3, ivs.length)];
            rateSteps.push({
              rate: midiToHz(rootM + semi) / arpInst.nativeHz,
              time: time + tk * tickSec,
            });
          }
          playPitchedVoice("arp", arpSrcn, rootM, time, durTicks * tickSec, 0.24 * arpDuck, "left", 0.08, {
            attackSec: 0.002,
            pluck: false,
            rateSteps,
          });
          hits.v2 = 0.82 * arpDuck;
        }
      } else if (chq2Mode === 3 || chq2Mode === 4 || chq2Mode === 5 || chq2Mode === 7) {
        // Musical 16th-note individual chord-tone arps (MEL_UP, MEL_UPDN, OCT_BOUNCE, SHIMMER)
        const ivs = bar.chord.intervals && bar.chord.intervals.length >= 2 ? bar.chord.intervals : [0, 4, 7];
        let pattern;
        if (chq2Mode === 3) pattern = [...ivs, ivs[0] + 12];
        else if (chq2Mode === 4) pattern = [...ivs, ivs[0] + 12, ...ivs.slice(1).reverse()];
        else if (chq2Mode === 5) pattern = [0, 12];
        else pattern = [12, 12 + (ivs[1] || 7), 24, 12 + (ivs[2] || 7)]; // SHIMMER high sparkle
        const semi = pattern[rowIdx % pattern.length];
        const noteM = Math.min(100, rootM + semi);
        playPitchedVoice("arp", arpSrcn, noteM, time, rowDurSec * 0.88, (chq2Mode === 7 ? 0.16 : 0.21) * arpDuck, "left", chq2Mode === 7 ? 0.22 : 0.12, {
          attackSec: 0.002,
          pluck: true,
        });
        hits.v2 = 0.78 * arpDuck;
      } else if (chq2Mode === 6 && (rowIdx % 2 === 0)) {
        // CHORD_8: pulsing 8th-note triad/power stab
        const ivs = bar.chord.intervals && bar.chord.intervals.length >= 2 ? bar.chord.intervals : [0, 4, 7];
        for (let k = 0; k < Math.min(3, ivs.length); k++) {
          playPitchedVoice("arp", arpSrcn, Math.min(96, rootM + ivs[k]), time, rowDurSec * 1.4, 0.09 * arpDuck, "left", 0.14, {
            attackSec: 0.003,
            pluck: true,
          });
        }
        hits.v2 = 0.85 * arpDuck;
      }
    } else {
      const skipRow =
        (bar.fissionRoll && rowIdx % 2 === 1) ||
        (bar.arpStyle === 1 && rowIdx % 2 === 1);

      if (!skipRow) {
        const xy = bar.chord.arpXy;
        const s1 = (xy >> 4) & 0x0f;
        const s2 = xy & 0x0f;
        const intervals = xy === 0x0c ? [0, 12, 0] : [0, s1, s2];
        const durTicks = bar.arpStyle === 0 ? 5 : 6;
        const arpAmp = (bar.halfTime ? 0.21 : 0.27) * arpDuck;

        if (arpInst) {
          const rateSteps = [];
          for (let tk = 0; tk < durTicks; tk++) {
            const semi = intervals[tk % 3];
            rateSteps.push({
              rate: midiToHz(rootM + semi) / arpInst.nativeHz,
              time: time + tk * tickSec,
            });
          }
          playPitchedVoice("arp", arpSrcn, rootM, time, durTicks * tickSec, arpAmp, "left", bar.halfTime ? 0.22 : 0.08, {
            attackSec: 0.002,
            pluck: false,
            rateSteps,
          });
        }
        hits.v2 = 0.85 * arpDuck;
      }
    }
  }

  // ---------------------------------------------------------------------------
  // V3: Bassline (SLAP_BASS / SAW_64 / SINE_64, ducked on kick, monophonic choke)
  // ---------------------------------------------------------------------------
  if (bar.bassEn && !bar.finalStab) {
    if (bar.subSine) {
      if (rowIdx === 0) {
        const subMidi = bar.chord.arpRoot - 12 + totalTrans;
        chokeVoice(state.activeBass, time);
        state.activeBass = playPitchedVoice("bass", 10, subMidi, time, bar.nRows * rowDurSec, 0.25, "center", 0.10, {
          attackSec: 0.015,
        });
        hits.v3 = 0.85;
      }
    } else {
      const bByte = bar.bassRows[rowIdx];
      const acc = Boolean(bByte & 0x80);
      const bNote = bByte & 0x7f;
      if (bNote >= 0x20) {
        let dRows = 1;
        while (rowIdx + dRows < bar.nRows && (bar.bassRows[rowIdx + dRows] & 0x7f) === 0x00) {
          dRows++;
        }
        const bSrcn = bank === "saw2029" ? 8 : bank === "velvet" ? 10 : 11; // SLAP_BASS
        const bAmp = (acc ? 0.23 : 0.19) * duck;
        chokeVoice(state.activeBass, time);
        state.activeBass = playPitchedVoice("bass", bSrcn, bNote + totalTrans, time, dRows * rowDurSec, bAmp, "center", 0.06, {
          attackSec: 0.003,
          pluck: bSrcn === 11,
        });
        hits.v3 = acc ? 1.0 : 0.78;
      }
    }
  }

  // ---------------------------------------------------------------------------
  // V4–V7: Drums & FX (KICK_909, SNARE_SNAP, HATS, CRASH, TOMS, KEY_STAB, RISER)
  // ---------------------------------------------------------------------------
  if (isKick) {
    playOneShot(12, time, 0.38, "center", 1.0, 0.0);
    hits.v4 = 1.0;
  }

  if (hasSnare) {
    playOneShot(13, time, 0.32, "center", 1.0, 0.20);
    playNoiseHit(time, 0.075, 0.10, "center", 2200, 0.14);
    hits.v5 = 1.0;
    if (bar.stutterFill && rowIdx >= 12) {
      playOneShot(13, time + rowDurSec * 0.5, 0.23, "center", 1.05, 0.16);
    }
  } else if (dm & DRUM_OH) {
    playOneShot(17, time, 0.17, "right", 1.0, 0.08);
    hits.v6 = 0.85;
  } else if (dm & DRUM_CH) {
    playNoiseHit(time, 0.036, 0.11, "left", 6500, 0.04);
    hits.v6 = 0.6;
  }

  if ((dm & DRUM_CR) || (bar.crashR0 && rowIdx === 0)) {
    playOneShot(14, time, 0.24, "right", 1.0, 0.26);
    hits.v7 = 0.95;
  }
  if (dm & DRUM_TH) {
    playOneShot(15, time, 0.23, "left", 1.19, 0.18);
    hits.v7 = Math.max(hits.v7, 0.85);
  }
  if (dm & DRUM_TM) {
    playOneShot(15, time, 0.23, "center", 0.875, 0.18);
    hits.v7 = Math.max(hits.v7, 0.85);
  }
  if (dm & DRUM_TL) {
    playOneShot(15, time, 0.24, "right", 0.625, 0.20);
    hits.v7 = Math.max(hits.v7, 0.9);
  }

  // Big Bang / Drop chord stab
  if (bar.stabR0 && rowIdx === 0) {
    const stabRate = Math.pow(2, totalTrans / 12.0);
    playOneShot(16, time, 0.30, "center", stabRate, 0.40);
    hits.v7 = 1.0;
  }

  // Build-up fission snare roll (Bar 2 of WRONG DECADE song)
  if (bar.fissionRoll && rowIdx < 15) {
    const g = 0.07 + 0.21 * (rowIdx / 14);
    playOneShot(13, time, g, "center", 0.98 + 0.015 * rowIdx, 0.16);
    hits.v5 = Math.max(hits.v5, 0.35 + 0.65 * (rowIdx / 14));
  }

  // Riser noise sweep on second half of bar
  if (bar.riserEn && rowIdx === 8) {
    const rLen = (bar.restR15 ? 7 : 8) * rowDurSec;
    const src = ctx.createBufferSource();
    src.buffer = noiseBuf;
    const bp = ctx.createBiquadFilter();
    bp.type = "bandpass";
    bp.frequency.setValueAtTime(550, time);
    bp.frequency.exponentialRampToValueAtTime(6200, time + rLen);
    bp.Q.value = 1.6;
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.01, time);
    gain.gain.exponentialRampToValueAtTime(0.20, time + rLen * 0.95);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + rLen);
    src.connect(bp);
    bp.connect(gain);
    gain.connect(graph.trackGains.drums);
    gain.connect(graph.echoSend);
    src.start(time, 0, rLen + 0.02);
    hits.v7 = 0.85;
  }

  // Final stab tail hit
  if (bar.finalStab && rowIdx === 0) {
    playOneShot(12, time, 0.38, "center", 1.0, 0.1);
    playOneShot(16, time, 0.30, "center", Math.pow(2, totalTrans / 12.0), 0.50);
    hits.v4 = 1.0;
    hits.v7 = 1.0;
  }

  return hits;
}

export class ChipSynth {
  constructor(soundfont) {
    this.soundfont = soundfont;
    this.ctx = null;
    this.graph = null;
    this.buffers = null;
    this.noiseBuf = null;

    this.echoModeId = "slapback";
    this.synthBank = "auto";
    this.transposeSemitones = 0;

    this.muted = { lead: false, echo: false, arp: false, bass: false, drums: false };
    this.solo = { lead: false, echo: false, arp: false, bass: false, drums: false };

    // Live visualizer states
    this.voiceVu = new Float32Array(8);
    this.trackVu = { lead: 0, echo: 0, arp: 0, bass: 0, drums: 0 };
    this.echoQueue = [];
    this.lastLeadMidi = 69;
    this.lastCounterMidi = 64;
    this.stepCounter = 0;
    this.activeLead = null;
    this.activeCounter = null;
    this.activeBass = null;
  }

  ensureContext() {
    if (this.ctx) {
      if (this.ctx.state !== "running") {
        this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;

    const ctx = new AudioCtx();
    this.ctx = ctx;

    // Unlock iOS WebKit (Chrome/Safari) synchronously inside the user gesture
    try {
      ctx.resume().catch(() => {});
      const unlockBuf = ctx.createBuffer(1, 1, ctx.sampleRate || 44100);
      const unlockSrc = ctx.createBufferSource();
      unlockSrc.buffer = unlockBuf;
      unlockSrc.connect(ctx.destination);
      unlockSrc.start(0);
    } catch (_) {
      // Ignore if environment disallows unlock probe
    }

    this.graph = buildAudioGraph(ctx, this.echoModeId, ctx.destination);
    this.buffers = createAudioBuffers(ctx, this.soundfont);
    this.noiseBuf = createNoiseBuffer(ctx, 1.4);
    this._applyMixer();
    return ctx;
  }

  setEchoMode(modeId) {
    this.echoModeId = ECHO_PRESETS[modeId] ? modeId : "slapback";
    if (!this.graph || !this.ctx) return;
    const cfg = ECHO_PRESETS[this.echoModeId];
    const now = this.ctx.currentTime;
    this.graph.delayL.delayTime.setTargetAtTime(cfg.delayL, now, 0.04);
    this.graph.delayR.delayTime.setTargetAtTime(cfg.delayR, now, 0.04);
    this.graph.fbL.gain.setTargetAtTime(cfg.fb, now, 0.04);
    this.graph.fbR.gain.setTargetAtTime(cfg.fb, now, 0.04);
    this.graph.echoReturn.gain.setTargetAtTime(cfg.wet, now, 0.04);
    this.graph.firL.frequency.setTargetAtTime(cfg.lpHz, now, 0.04);
    this.graph.firR.frequency.setTargetAtTime(cfg.lpHz, now, 0.04);
  }

  setSynthBank(bankId) {
    this.synthBank = bankId || "auto";
  }

  setTranspose(semitones) {
    this.transposeSemitones = semitones | 0;
  }

  setMuted(track, isMuted) {
    this.muted[track] = Boolean(isMuted);
    this._applyMixer();
  }

  setSolo(track, isSolo) {
    this.solo[track] = Boolean(isSolo);
    this._applyMixer();
  }

  _applyMixer() {
    if (!this.graph || !this.ctx) return;
    const anySolo = TRACK_KEYS.some((k) => this.solo[k]);
    const now = this.ctx.currentTime;
    for (const k of TRACK_KEYS) {
      const active = anySolo ? this.solo[k] : !this.muted[k];
      this.graph.trackGains[k].gain.setTargetAtTime(active ? 1.0 : 0.0, now, 0.015);
    }
  }

  resetSequenceState() {
    this.echoQueue = [];
    this.lastLeadMidi = 69;
    this.lastCounterMidi = 64;
    this.stepCounter = 0;
    this.activeLead = null;
    this.activeCounter = null;
    this.activeBass = null;
  }

  scheduleRow(phrase, barIdx, rowIdx, time, rowDurSec) {
    const ctx = this.ensureContext();
    if (!ctx) return null;

    const state = {
      ctx,
      graph: this.graph,
      buffers: this.buffers,
      soundfont: this.soundfont,
      noiseBuf: this.noiseBuf,
      echoQueue: this.echoQueue,
      lastLeadMidi: this.lastLeadMidi,
      lastCounterMidi: this.lastCounterMidi,
      stepCounter: this.stepCounter,
      activeLead: this.activeLead,
      activeCounter: this.activeCounter,
      activeBass: this.activeBass,
    };

    const hits = scheduleRowOnGraph(state, phrase, barIdx, rowIdx, time, rowDurSec, {
      transposeSemitones: this.transposeSemitones,
      synthBank: this.synthBank,
    });

    this.lastLeadMidi = state.lastLeadMidi;
    this.lastCounterMidi = state.lastCounterMidi;
    this.stepCounter = state.stepCounter;
    this.activeLead = state.activeLead;
    this.activeCounter = state.activeCounter;
    this.activeBass = state.activeBass;
    return hits;
  }

  pushVisualHits(hits) {
    if (!hits) return;
    const vals = [hits.v0, hits.v1, hits.v2, hits.v3, hits.v4, hits.v5, hits.v6, hits.v7];
    for (let i = 0; i < 8; i++) {
      if (vals[i] > this.voiceVu[i]) this.voiceVu[i] = vals[i];
    }
    this.trackVu.lead = Math.max(this.trackVu.lead, hits.v0);
    this.trackVu.echo = Math.max(this.trackVu.echo, hits.v1);
    this.trackVu.arp = Math.max(this.trackVu.arp, hits.v2);
    this.trackVu.bass = Math.max(this.trackVu.bass, hits.v3);
    this.trackVu.drums = Math.max(this.trackVu.drums, hits.v4, hits.v5, hits.v6, hits.v7);
  }

  tickVisuals(dt = 0.016) {
    const decay = Math.exp(-dt * 9.5);
    for (let i = 0; i < 8; i++) {
      this.voiceVu[i] *= decay;
      if (this.voiceVu[i] < 0.01) this.voiceVu[i] = 0;
    }
    for (const k of TRACK_KEYS) {
      this.trackVu[k] *= decay;
      if (this.trackVu[k] < 0.01) this.trackVu[k] = 0;
    }
  }

  getWaveform(outArray) {
    if (!this.graph || !this.graph.analyser) {
      outArray.fill(0);
      return false;
    }
    this.graph.analyser.getFloatTimeDomainData(outArray);
    return true;
  }

  /**
   * Render an array of generated Phrase objects into a downloadable 32 kHz stereo 16-bit WAV Blob.
   */
  async renderPhrasesToWavBlob(phrases, bpm) {
    if (!phrases || phrases.length === 0) throw new Error("No phrases to export");
    const rowDurSec = 60.0 / bpm / 4.0;
    let totalRows = 0;
    for (const p of phrases) {
      for (const b of p.bars) totalRows += b.nRows;
    }
    const totalSec = totalRows * rowDurSec + 0.85;
    const totalSamples = Math.ceil(totalSec * SDSP_SAMPLE_RATE);

    const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!OfflineCtx) throw new Error("OfflineAudioContext not supported in this browser");

    const offCtx = new OfflineCtx(2, totalSamples, SDSP_SAMPLE_RATE);
    const graph = buildAudioGraph(offCtx, this.echoModeId, offCtx.destination);
    const buffers = createAudioBuffers(offCtx, this.soundfont);
    const noiseBuf = createNoiseBuffer(offCtx, 1.4);

    // Apply current mute/solo mix to offline render
    const anySolo = TRACK_KEYS.some((k) => this.solo[k]);
    for (const k of TRACK_KEYS) {
      const active = anySolo ? this.solo[k] : !this.muted[k];
      graph.trackGains[k].gain.value = active ? 1.0 : 0.0;
    }

    const state = {
      ctx: offCtx,
      graph,
      buffers,
      soundfont: this.soundfont,
      noiseBuf,
      echoQueue: [],
      lastLeadMidi: 69,
      lastCounterMidi: 64,
      stepCounter: 0,
      activeLead: null,
      activeCounter: null,
      activeBass: null,
    };

    let t = 0.02;
    for (const p of phrases) {
      for (let bi = 0; bi < p.bars.length; bi++) {
        const bar = p.bars[bi];
        for (let ri = 0; ri < bar.nRows; ri++) {
          scheduleRowOnGraph(state, p, bi, ri, t, rowDurSec, {
            transposeSemitones: this.transposeSemitones,
            synthBank: this.synthBank,
          });
          t += rowDurSec;
        }
      }
    }

    const rendered = await offCtx.startRendering();
    return audioBufferToWavBlob(rendered);
  }
}

function audioBufferToWavBlob(buffer) {
  const numCh = buffer.numberOfChannels;
  const sampleRate = buffer.sampleRate;
  const numSamples = buffer.length;
  const dataBytes = numSamples * numCh * 2;
  const ab = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(ab);

  const writeStr = (off, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, numCh, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * numCh * 2, true);
  view.setUint16(32, numCh * 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataBytes, true);

  const chData = [];
  for (let c = 0; c < numCh; c++) chData.push(buffer.getChannelData(c));

  let off = 44;
  for (let i = 0; i < numSamples; i++) {
    for (let c = 0; c < numCh; c++) {
      const s = Math.max(-1, Math.min(1, chData[c][i]));
      view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      off += 2;
    }
  }
  return new Blob([ab], { type: "audio/wav" });
}
