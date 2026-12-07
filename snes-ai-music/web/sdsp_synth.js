/**
 * Authentic 16-bit SNES Sony S-DSP Web Audio Synthesizer, Stereo FIR Echo Bus,
 * Infinite Lookahead Double-Buffer Scheduler, and Browser Session WAV Exporter.
 *
 * Maps the 8 S-DSP hardware voices:
 *   Voice 0     : Lead melody (8 BRR-inspired wavetable patches + vibrato)
 *   Voice 1     : Bass (8 punchy SNES bass patches)
 *   Voices 2–4  : 3-voice stereo-panned Chords / Arpeggios
 *   Voices 5–7  : Kick, Snare/Tom, Hi-Hat/Crash percussion
 *   Echo Bus    : Cross-coupled stereo feedback delay + warm lowpass FIR filter
 */

import {
  ECHO_MODES,
  STYLE_INFO,
  CHORD_NAMES,
  ARP_NAMES,
  midiToSdspFreq,
  decodeBar,
} from "./music_engine.js";

function createPeriodicWaveFromHarmonics(ctx, amps, phases = null) {
  const n = amps.length;
  const real = new Float32Array(n + 1);
  const imag = new Float32Array(n + 1);
  for (let i = 0; i < n; i++) {
    const ph = phases ? phases[i] || 0 : 0;
    real[i + 1] = amps[i] * Math.sin(ph);
    imag[i + 1] = amps[i] * Math.cos(ph);
  }
  return ctx.createPeriodicWave(real, imag, { disableNormalization: false });
}

function makeSoftClipCurve(amount = 1.6) {
  const n = 1024;
  const curve = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const x = (i * 2) / n - 1;
    curve[i] = Math.tanh(x * amount);
  }
  return curve;
}

export class SnesSdspSynth {
  constructor(model) {
    this.model = model;
    this.ctx = null;
    this.masterGain = null;
    this.compressor = null;
    this.analyser = null;
    this.noiseBuffer = null;
    this.waves = null;
    this.crunchCurve = makeSoftClipCurve(2.2);

    // Stereo S-DSP FIR echo nodes
    this.echoSend = null;
    this.echoReturn = null;
    this.delayL = null;
    this.delayR = null;
    this.fbL = null;
    this.fbR = null;
    this.firL = null;
    this.firR = null;

    // Mixer track gains
    this.trackGains = { lead: null, chords: null, bass: null, drums: null };
    this.muted = { lead: false, chords: false, bass: false, drums: false };
    this.solo = { lead: false, chords: false, bass: false, drums: false };

    // Live audio controls
    this.echoModeId = "hall";
    this.transposeSemitones = 0;
    this.tempoOverrideBpm = null; // null = follow style's native BPM
    this.currentStyleId = 0;

    // Visual VU envelopes (decayed every animation frame)
    this.vu = { lead: 0, chords: 0, bass: 0, drums: 0 };
    this.activeVoices = [false, false, false, false, false, false, false, false];
    this.voiceExpiry = new Float64Array(8);
    this.activePitches = new Int16Array(8);

    // Held notes for seamless sustain across step & bar boundaries
    this._liveLead = null;
    this._liveBass = null;
    this._liveChords = [];
    this._previewTimeout = null;
  }

  ensureContext() {
    if (this.ctx) {
      if (this.ctx.state === "suspended") {
        this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;

    const ctx = new AudioCtx();
    this.ctx = ctx;

    // Master chain: tracks -> compressor -> masterGain -> analyser -> destination
    this.compressor = ctx.createDynamicsCompressor();
    this.compressor.threshold.value = -14;
    this.compressor.knee.value = 18;
    this.compressor.ratio.value = 4;
    this.compressor.attack.value = 0.004;
    this.compressor.release.value = 0.14;

    this.masterGain = ctx.createGain();
    this.masterGain.gain.value = 0.86;

    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.smoothingTimeConstant = 0.72;

    this.compressor.connect(this.masterGain);
    this.masterGain.connect(this.analyser);
    this.analyser.connect(ctx.destination);

    // Per-track buses
    for (const k of ["lead", "chords", "bass", "drums"]) {
      const g = ctx.createGain();
      g.gain.value = 1.0;
      g.connect(this.compressor);
      this.trackGains[k] = g;
    }

    // Sony S-DSP Stereo 8-Tap FIR Echo Bus (cross-coupled ping-pong with warm lowpass)
    this.echoSend = ctx.createGain();
    this.echoSend.gain.value = 1.0;

    this.delayL = ctx.createDelay(0.6);
    this.delayR = ctx.createDelay(0.6);
    this.firL = ctx.createBiquadFilter();
    this.firL.type = "lowpass";
    this.firL.frequency.value = 2650;
    this.firL.Q.value = 0.7;

    this.firR = ctx.createBiquadFilter();
    this.firR.type = "lowpass";
    this.firR.frequency.value = 2450;
    this.firR.Q.value = 0.7;

    this.fbL = ctx.createGain();
    this.fbR = ctx.createGain();

    this.echoReturn = ctx.createGain();
    this.echoReturn.gain.value = 0.34;

    const merger = ctx.createChannelMerger(2);
    const splitter = ctx.createChannelSplitter(2);

    this.echoSend.connect(splitter);
    splitter.connect(this.delayL, 0);
    splitter.connect(this.delayR, 1);

    this.delayL.connect(this.firL);
    this.delayR.connect(this.firR);

    // Cross-coupled stereo feedback (classic SNES spacious ping-pong)
    this.firL.connect(this.fbL);
    this.fbL.connect(this.delayR);
    this.firR.connect(this.fbR);
    this.fbR.connect(this.delayL);

    this.firL.connect(merger, 0, 0);
    this.firR.connect(merger, 0, 1);
    merger.connect(this.echoReturn);
    this.echoReturn.connect(this.compressor);

    // Build authentic BRR-inspired wavetables
    this.waves = {
      lead: [
        createPeriodicWaveFromHarmonics(ctx, [0.85, 0.44, 0.28, 0.08, 0.14, 0.05, 0.07]), // 0: Warm Pulse
        createPeriodicWaveFromHarmonics(ctx, [0.76, 0.52, 0.40, 0.28, 0.20, 0.14, 0.10, 0.06]), // 1: Crunch Saw
        createPeriodicWaveFromHarmonics(ctx, [0.96, 0.18, 0.07, 0.02, 0.01]), // 2: Airy Flute
        createPeriodicWaveFromHarmonics(ctx, [0.90, 0.28, 0.16, 0.04, 0.10, 0.03]), // 3: Crystal Bell
        createPeriodicWaveFromHarmonics(ctx, [0.72, 0.46, 0.30, 0.24, 0.12, 0.14, 0.06, 0.09]), // 4: Pipe Organ
        createPeriodicWaveFromHarmonics(ctx, [0.96, 0.06, 0.16, 0.02, 0.05]), // 5: Ocarina
        createPeriodicWaveFromHarmonics(ctx, [0.74, 0.48, 0.36, 0.24, 0.18, 0.12, 0.08], [0, 0.4, 0.1, 0.6, 0.2, 0, 0]), // 6: Cyber Synth
        createPeriodicWaveFromHarmonics(ctx, [0.78, 0.52, 0.38, 0.22, 0.12, 0.06]), // 7: Hero Brass
      ],
      bass: [
        createPeriodicWaveFromHarmonics(ctx, [0.92, 0.28, 0.12, 0.04]), // 0: Tri Bass
        createPeriodicWaveFromHarmonics(ctx, [0.76, 0.48, 0.28, 0.16, 0.10]), // 1: Pick Bass
        createPeriodicWaveFromHarmonics(ctx, [0.98, 0.16, 0.04]), // 2: Sub Sine
        createPeriodicWaveFromHarmonics(ctx, [0.82, 0.40, 0.22, 0.14, 0.08]), // 3: Moog Bass
        createPeriodicWaveFromHarmonics(ctx, [0.85, 0.36, 0.20, 0.10]), // 4: Contrabass
        createPeriodicWaveFromHarmonics(ctx, [0.94, 0.24, 0.08]), // 5: Pizz Bass
        createPeriodicWaveFromHarmonics(ctx, [0.70, 0.46, 0.32, 0.22, 0.15, 0.10]), // 6: Saw Bass
        createPeriodicWaveFromHarmonics(ctx, [0.84, 0.42, 0.24, 0.12]), // 7: Fanfare Tuba
      ],
      chord: [
        createPeriodicWaveFromHarmonics(ctx, [0.82, 0.38, 0.22, 0.12, 0.06]), // 0: Strings
        createPeriodicWaveFromHarmonics(ctx, [0.76, 0.44, 0.30, 0.18, 0.10]), // 1: Power Strings
        createPeriodicWaveFromHarmonics(ctx, [0.94, 0.20, 0.08, 0.03]), // 2: Wet Pad
        createPeriodicWaveFromHarmonics(ctx, [0.88, 0.32, 0.18, 0.09, 0.04]), // 3: JRPG Harp
        createPeriodicWaveFromHarmonics(ctx, [0.84, 0.32, 0.22, 0.08, 0.05]), // 4: Choir Pad
        createPeriodicWaveFromHarmonics(ctx, [0.86, 0.36, 0.20, 0.10]), // 5: Lute Pluck
        createPeriodicWaveFromHarmonics(ctx, [0.78, 0.42, 0.28, 0.16, 0.09]), // 6: Synth Pad
        createPeriodicWaveFromHarmonics(ctx, [0.80, 0.44, 0.26, 0.14]), // 7: Brass Swell
      ],
    };

    // Pre-generate crisp white noise buffer for SNES percussion (SNARE / HAT / CRASH)
    const len = ctx.sampleRate;
    const nb = ctx.createBuffer(1, len, ctx.sampleRate);
    const ch = nb.getChannelData(0);
    let seed = 0x1993;
    for (let i = 0; i < len; i++) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      ch[i] = ((seed >>> 16) / 32768) - 1.0;
    }
    this.noiseBuffer = nb;

    this.applyMixerGains();
    this.applyEchoProfile(this.currentStyleId);
    return ctx;
  }

  getEchoMode() {
    return ECHO_MODES.find((m) => m.id === this.echoModeId) || ECHO_MODES[1];
  }

  setEchoMode(modeId) {
    this.echoModeId = modeId;
    this.applyEchoProfile(this.currentStyleId);
  }

  setTranspose(semitones) {
    this.transposeSemitones = semitones;
  }

  setTempoOverride(bpmOrNull) {
    this.tempoOverrideBpm = bpmOrNull;
  }

  getEffectiveBpm(styleId) {
    if (this.tempoOverrideBpm) return this.tempoOverrideBpm;
    return this.model.styleMeta[styleId].bpm;
  }

  setTrackMute(track, isMuted) {
    this.muted[track] = !!isMuted;
    this.applyMixerGains();
  }

  setTrackSolo(track, isSolo) {
    this.solo[track] = !!isSolo;
    this.applyMixerGains();
  }

  isTrackAudible(track) {
    const anySolo = this.solo.lead || this.solo.chords || this.solo.bass || this.solo.drums;
    if (anySolo) return this.solo[track] && !this.muted[track];
    return !this.muted[track];
  }

  applyMixerGains() {
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    for (const k of ["lead", "chords", "bass", "drums"]) {
      const g = this.trackGains[k];
      if (!g) continue;
      const target = this.isTrackAudible(k) ? 1.0 : 0.0;
      g.gain.cancelScheduledValues(now);
      g.gain.setTargetAtTime(target, now, 0.015);
    }
  }

  applyEchoProfile(styleId) {
    this.currentStyleId = styleId;
    if (!this.ctx || !this.delayL) return;
    const spec = this.model.styleMeta[styleId];
    const mode = this.getEchoMode();
    const now = this.ctx.currentTime;

    const baseDelay = Math.max(0.06, spec.echoDelay * 0.044 * mode.delayScale);
    this.delayL.delayTime.setTargetAtTime(baseDelay, now, 0.04);
    this.delayR.delayTime.setTargetAtTime(baseDelay * 1.17, now, 0.04);

    const fb = Math.min(0.76, (spec.echoFb / 112.0) * mode.fbScale);
    const wet = Math.min(0.68, (spec.echoVol / 88.0) * mode.volScale);

    this.fbL.gain.setTargetAtTime(fb, now, 0.04);
    this.fbR.gain.setTargetAtTime(fb * 0.94, now, 0.04);
    this.echoReturn.gain.setTargetAtTime(wet, now, 0.04);
  }

  stopAllVoices() {
    const now = this.ctx ? this.ctx.currentTime : 0;
    if (this._liveLead) {
      this._releaseVoice(this._liveLead, now);
      this._liveLead = null;
    }
    if (this._liveBass) {
      this._releaseVoice(this._liveBass, now);
      this._liveBass = null;
    }
    for (const ch of this._liveChords) {
      if (ch) this._releaseVoice(ch, now);
    }
    this._liveChords = [];
    this.activeVoices.fill(false);
    this.vu.lead = 0;
    this.vu.chords = 0;
    this.vu.bass = 0;
    this.vu.drums = 0;
  }

  _releaseVoice(handle, time, relSec = 0.035) {
    if (!handle || !this.ctx) return;
    try {
      const g = handle.env.gain;
      g.cancelScheduledValues(time);
      g.setValueAtTime(Math.max(0.0001, handle.peakGain * 0.55), time);
      g.exponentialRampToValueAtTime(0.0001, time + relSec);
      for (const osc of handle.oscs) {
        osc.stop(time + relSec + 0.015);
      }
    } catch (_) {
      // ignore already-stopped oscillator
    }
  }

  /**
   * Schedule one eighth-note step (`stepIdx` in 0..7) of a decoded bar at exact Web Audio `time`.
   */
  scheduleStep(decBar, stepIdx, time, stepDur) {
    const ctx = this.ensureContext();
    if (!ctx) return;

    const spec = this.model.styleMeta[decBar.styleId];
    if (stepIdx === 0) {
      this.applyEchoProfile(decBar.styleId);
    }

    const dynScale = decBar.dynScale;
    const leadGain = (spec.leadVol / 127) * dynScale * 0.25;
    const bassGain = (spec.bassVol / 127) * dynScale * 0.29;
    const chordGain = (spec.chordVol / 127) * dynScale * 0.105;
    const drumGain = (spec.drumVol / 127) * dynScale * 0.28;

    // 1. Voice 0: Lead
    const leadEv = decBar.leadSteps[stepIdx];
    if (leadEv.act === "note" && leadEv.midi !== null) {
      if (this._liveLead) {
        this._releaseVoice(this._liveLead, time, 0.025);
      }
      // Look ahead in current bar for holds to set natural sustain envelope
      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.leadSteps[k].act === "hold") holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.85);
      this._liveLead = this._triggerLead(spec.leadPatch, leadEv.midi + this.transposeSemitones, time, dur, leadGain);
      this._markVoice(0, leadEv.midi, time + stepDur * holdSteps);
      if (this.isTrackAudible("lead")) this.vu.lead = Math.min(1, 0.72 + dynScale * 0.28);
    } else if (leadEv.act === "rest") {
      if (this._liveLead) {
        this._releaseVoice(this._liveLead, time, 0.03);
        this._liveLead = null;
      }
    } else if (leadEv.act === "hold" && this._liveLead) {
      this._markVoice(0, this.activePitches[0], time + stepDur);
      if (this.isTrackAudible("lead")) this.vu.lead = Math.max(this.vu.lead, 0.45);
    }

    // 2. Voice 1: Bass
    const bassEv = decBar.bassSteps[stepIdx];
    if (bassEv.act === "note" && bassEv.midi !== null) {
      if (this._liveBass) {
        this._releaseVoice(this._liveBass, time, 0.02);
      }
      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.bassSteps[k].act === "hold") holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.35);
      this._liveBass = this._triggerBass(spec.bassPatch, bassEv.midi + this.transposeSemitones, time, dur, bassGain);
      this._markVoice(1, bassEv.midi, time + stepDur * holdSteps);
      if (this.isTrackAudible("bass")) this.vu.bass = Math.min(1, 0.76 + dynScale * 0.24);
    } else if (bassEv.act === "rest") {
      if (this._liveBass) {
        this._releaseVoice(this._liveBass, time, 0.02);
        this._liveBass = null;
      }
    } else if (bassEv.act === "hold" && this._liveBass) {
      this._markVoice(1, this.activePitches[1], time + stepDur);
      if (this.isTrackAudible("bass")) this.vu.bass = Math.max(this.vu.bass, 0.42);
    }

    // 3. Voices 2–4: 3-Voice Stereo Chords / Arpeggios
    const arpEv = decBar.arpEvents[stepIdx];
    if (arpEv.rest) {
      for (const ch of this._liveChords) this._releaseVoice(ch, time, 0.04);
      this._liveChords = [];
    } else if (!arpEv.hold && arpEv.voiced.length > 0) {
      // Gentle release of previous chord voices
      for (const ch of this._liveChords) this._releaseVoice(ch, time, 0.065);
      this._liveChords = [];

      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.arpEvents[k].hold) holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.45);
      const pans = [-0.42, 0.06, 0.42];
      arpEv.voiced.forEach((midi, vi) => {
        const handle = this._triggerChordVoice(
          spec.chordPatch,
          midi + this.transposeSemitones,
          time,
          dur,
          chordGain,
          pans[vi % 3]
        );
        this._liveChords.push(handle);
        this._markVoice(2 + (vi % 3), midi, time + stepDur * holdSteps);
      });
      if (this.isTrackAudible("chords")) this.vu.chords = Math.min(1, 0.56 + arpEv.voiced.length * 0.14);
    } else if (arpEv.hold && this._liveChords.length > 0) {
      for (let vi = 0; vi < this._liveChords.length && vi < 3; vi++) {
        this._markVoice(2 + vi, this.activePitches[2 + vi], time + stepDur);
      }
      if (this.isTrackAudible("chords")) this.vu.chords = Math.max(this.vu.chords, 0.36);
    }

    // 4. Voices 5–7: Percussion
    const dmask = decBar.drumSteps[stepIdx];
    if (dmask) {
      this._triggerDrums(dmask, time, drumGain);
      if (dmask & 0x01) this._markVoice(5, 36, time + 0.14);
      if (dmask & (0x02 | 0x10)) this._markVoice(6, 40, time + 0.14);
      if (dmask & (0x04 | 0x08)) this._markVoice(7, 46, time + (dmask & 0x08 ? 0.24 : 0.07));
      if (this.isTrackAudible("drums")) {
        const punch = (dmask & 0x01 ? 0.45 : 0) + (dmask & 0x02 ? 0.42 : 0) + (dmask & 0x08 ? 0.35 : 0.18);
        this.vu.drums = Math.min(1, Math.max(this.vu.drums, punch));
      }
    }
  }

  _markVoice(idx, midi, expiry) {
    this.activeVoices[idx] = true;
    this.activePitches[idx] = midi;
    this.voiceExpiry[idx] = expiry;
  }

  decayMeters(dtSec) {
    const rate = Math.exp(-dtSec * 6.5);
    this.vu.lead *= rate;
    this.vu.chords *= rate;
    this.vu.bass *= rate;
    this.vu.drums *= rate;

    if (this.ctx) {
      const now = this.ctx.currentTime;
      for (let i = 0; i < 8; i++) {
        if (this.activeVoices[i] && now > this.voiceExpiry[i]) {
          this.activeVoices[i] = false;
        }
      }
    }
  }

  getWaveformBytes(outArray) {
    if (!this.analyser) {
      outArray.fill(128);
      return outArray;
    }
    this.analyser.getByteTimeDomainData(outArray);
    return outArray;
  }

  _triggerLead(patch, midi, time, dur, gain) {
    const ctx = this.ctx;
    const freq = midiToSdspFreq(this.model, midi);
    const osc = ctx.createOscillator();
    osc.setPeriodicWave(this.waves.lead[patch & 7]);
    osc.frequency.setValueAtTime(freq, time);

    const oscs = [osc];

    // Subtle SNES vibrato LFO on expressive patches
    if (patch !== 3 && patch !== 4) {
      const lfo = ctx.createOscillator();
      const lfoGain = ctx.createGain();
      lfo.frequency.value = patch === 2 || patch === 5 ? 5.2 : 5.8;
      lfoGain.gain.setValueAtTime(0, time);
      lfoGain.gain.linearRampToValueAtTime(freq * 0.0048, time + 0.14);
      lfo.connect(lfoGain);
      lfoGain.connect(osc.frequency);
      lfo.start(time);
      oscs.push(lfo);
    }

    // Optional detuned unison layer for Cyber Synth & Crunch Saw
    let srcNode = osc;
    const mixNode = ctx.createGain();
    mixNode.gain.value = 1.0;
    osc.connect(mixNode);

    if (patch === 6 || patch === 1) {
      const osc2 = ctx.createOscillator();
      osc2.setPeriodicWave(this.waves.lead[patch & 7]);
      osc2.frequency.setValueAtTime(freq * (patch === 6 ? 1.0045 : 0.997), time);
      const g2 = ctx.createGain();
      g2.gain.value = 0.55;
      osc2.connect(g2);
      g2.connect(mixNode);
      osc2.start(time);
      oscs.push(osc2);
    }

    // Patch-specific filter / tone shaping (SNES Gaussian warmth)
    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    if (patch === 7) {
      // Brass bright swell
      filter.frequency.setValueAtTime(900, time);
      filter.frequency.exponentialRampToValueAtTime(3900, time + 0.055);
    } else if (patch === 2 || patch === 5) {
      filter.frequency.setValueAtTime(2700, time);
    } else if (patch === 3) {
      filter.frequency.setValueAtTime(6200, time);
    } else {
      filter.frequency.setValueAtTime(4200, time);
    }
    filter.Q.value = patch === 6 ? 1.8 : 0.8;

    if (patch === 1) {
      const shaper = ctx.createWaveShaper();
      shaper.curve = this.crunchCurve;
      mixNode.connect(shaper);
      shaper.connect(filter);
    } else {
      mixNode.connect(filter);
    }

    const env = ctx.createGain();
    const atk = patch === 2 ? 0.032 : patch === 5 ? 0.022 : patch === 7 ? 0.018 : 0.007;
    const decayRate = patch === 3 ? 0.36 : patch === 4 ? 0.85 : 0.62;
    env.gain.setValueAtTime(0.0001, time);
    env.gain.linearRampToValueAtTime(gain, time + atk);
    env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain * decayRate), time + Math.max(0.09, dur));
    env.gain.exponentialRampToValueAtTime(0.0001, time + dur + 0.09);

    const pan = ctx.createStereoPanner();
    pan.pan.value = 0.08;

    filter.connect(env);
    env.connect(pan);
    pan.connect(this.trackGains.lead);

    // Send lead to S-DSP stereo echo bus
    const send = ctx.createGain();
    send.gain.value = 0.72;
    pan.connect(send);
    send.connect(this.echoSend);

    osc.start(time);
    for (const o of oscs) {
      o.stop(time + dur + 0.14);
    }
    return { oscs, env, peakGain: gain };
  }

  _triggerBass(patch, midi, time, dur, gain) {
    const ctx = this.ctx;
    const freq = midiToSdspFreq(this.model, midi);
    const osc = ctx.createOscillator();
    osc.setPeriodicWave(this.waves.bass[patch & 7]);
    osc.frequency.setValueAtTime(freq, time);

    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    const startCut = patch === 1 || patch === 6 ? 1950 : patch === 3 ? 1350 : 950;
    const endCut = patch === 2 ? 420 : 580;
    filter.frequency.setValueAtTime(startCut, time);
    filter.frequency.exponentialRampToValueAtTime(endCut, time + 0.14);
    filter.Q.value = patch === 3 || patch === 6 ? 2.2 : 0.8;

    const env = ctx.createGain();
    const atk = patch === 4 || patch === 7 ? 0.012 : 0.004;
    const tail = patch === 5 ? Math.min(dur, 0.16) : dur;
    env.gain.setValueAtTime(0.0001, time);
    env.gain.linearRampToValueAtTime(gain, time + atk);
    env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain * (patch === 5 ? 0.18 : 0.52)), time + tail);
    env.gain.exponentialRampToValueAtTime(0.0001, time + tail + 0.05);

    osc.connect(filter);
    filter.connect(env);
    env.connect(this.trackGains.bass);

    // Subtle bass send so low end stays tight
    const send = ctx.createGain();
    send.gain.value = 0.08;
    env.connect(send);
    send.connect(this.echoSend);

    osc.start(time);
    osc.stop(time + tail + 0.08);
    return { oscs: [osc], env, peakGain: gain };
  }

  _triggerChordVoice(patch, midi, time, dur, gain, panVal) {
    const ctx = this.ctx;
    const freq = midiToSdspFreq(this.model, midi);
    const osc = ctx.createOscillator();
    osc.setPeriodicWave(this.waves.chord[patch & 7]);
    osc.frequency.setValueAtTime(freq, time);

    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    const isPluck = patch === 3 || patch === 5;
    filter.frequency.setValueAtTime(isPluck ? 4600 : 2800, time);
    if (isPluck) {
      filter.frequency.exponentialRampToValueAtTime(1400, time + Math.min(0.28, dur));
    }

    const env = ctx.createGain();
    const atk = isPluck ? 0.005 : patch === 2 || patch === 4 ? 0.028 : 0.014;
    env.gain.setValueAtTime(0.0001, time);
    env.gain.linearRampToValueAtTime(gain, time + atk);
    env.gain.exponentialRampToValueAtTime(
      Math.max(0.0002, gain * (isPluck ? 0.22 : 0.68)),
      time + Math.max(0.08, dur)
    );
    env.gain.exponentialRampToValueAtTime(0.0001, time + dur + 0.08);

    const pan = ctx.createStereoPanner();
    pan.pan.value = panVal;

    osc.connect(filter);
    filter.connect(env);
    env.connect(pan);
    pan.connect(this.trackGains.chords);

    const send = ctx.createGain();
    send.gain.value = 0.85;
    pan.connect(send);
    send.connect(this.echoSend);

    osc.start(time);
    osc.stop(time + dur + 0.12);
    return { oscs: [osc], env, peakGain: gain };
  }

  _triggerDrums(mask, time, gain) {
    const ctx = this.ctx;
    const dest = this.trackGains.drums;

    // 0x01: KICK
    if (mask & 0x01) {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(168, time);
      osc.frequency.exponentialRampToValueAtTime(46, time + 0.085);

      const env = ctx.createGain();
      env.gain.setValueAtTime(gain * 1.15, time);
      env.gain.exponentialRampToValueAtTime(0.0001, time + 0.16);

      osc.connect(env);
      env.connect(dest);
      osc.start(time);
      osc.stop(time + 0.18);
    }

    // 0x02: SNARE
    if (mask & 0x02) {
      const noise = ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = 1850;
      bp.Q.value = 0.9;
      const nEnv = ctx.createGain();
      nEnv.gain.setValueAtTime(gain * 0.78, time);
      nEnv.gain.exponentialRampToValueAtTime(0.0001, time + 0.13);
      noise.connect(bp);
      bp.connect(nEnv);
      nEnv.connect(dest);

      const send = ctx.createGain();
      send.gain.value = 0.22;
      nEnv.connect(send);
      send.connect(this.echoSend);

      noise.start(time);
      noise.stop(time + 0.15);

      const body = ctx.createOscillator();
      body.type = "triangle";
      body.frequency.setValueAtTime(210, time);
      body.frequency.exponentialRampToValueAtTime(125, time + 0.055);
      const bEnv = ctx.createGain();
      bEnv.gain.setValueAtTime(gain * 0.56, time);
      bEnv.gain.exponentialRampToValueAtTime(0.0001, time + 0.085);
      body.connect(bEnv);
      bEnv.connect(dest);
      body.start(time);
      body.stop(time + 0.10);
    }

    // 0x04: CLOSED HI-HAT
    if (mask & 0x04) {
      const noise = ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const hp = ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 6400;
      const env = ctx.createGain();
      env.gain.setValueAtTime(gain * 0.34, time);
      env.gain.exponentialRampToValueAtTime(0.0001, time + 0.045);
      noise.connect(hp);
      hp.connect(env);
      env.connect(dest);
      noise.start(time);
      noise.stop(time + 0.06);
    }

    // 0x08: CRASH / OPEN HAT
    if (mask & 0x08) {
      const noise = ctx.createBufferSource();
      noise.buffer = this.noiseBuffer;
      const hp = ctx.createBiquadFilter();
      hp.type = "highpass";
      hp.frequency.value = 4400;
      const env = ctx.createGain();
      env.gain.setValueAtTime(gain * 0.50, time);
      env.gain.exponentialRampToValueAtTime(0.0001, time + 0.34);
      noise.connect(hp);
      hp.connect(env);
      env.connect(dest);

      const send = ctx.createGain();
      send.gain.value = 0.42;
      env.connect(send);
      send.connect(this.echoSend);

      noise.start(time);
      noise.stop(time + 0.36);
    }

    // 0x10: TOM
    if (mask & 0x10) {
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(188, time);
      osc.frequency.exponentialRampToValueAtTime(84, time + 0.12);
      const env = ctx.createGain();
      env.gain.setValueAtTime(gain * 0.78, time);
      env.gain.exponentialRampToValueAtTime(0.0001, time + 0.16);
      osc.connect(env);
      env.connect(dest);
      osc.start(time);
      osc.stop(time + 0.18);
    }
  }

  /**
   * Audition a 1-bar Chord + Arp pattern directly through the S-DSP synth
   * (used by the interactive 16-Chord & 8-Arp Harmony Explorer).
   */
  previewChordArp(chordId, arpMode, styleId = this.currentStyleId) {
    const ctx = this.ensureContext();
    if (!ctx) return;
    this.applyEchoProfile(styleId);
    const spec = this.model.styleMeta[styleId];
    const stepDur = 30.0 / spec.bpm;
    const now = ctx.currentTime + 0.02;
    const pat = this.model.arpPatterns[arpMode];
    const notes = this.model.chordNotes[chordId];
    const pans = [-0.4, 0.05, 0.4];

    // Gentle root bass anchor on beat 1
    this._triggerBass(spec.bassPatch, Math.max(40, notes[0] - 12) + this.transposeSemitones, now, stepDur * 3.6, 0.20);

    for (let s = 0; s < 8; s++) {
      const cmd = pat[s];
      if (cmd === 0x10 || cmd === 0x00) continue;
      let holdSteps = 1;
      for (let k = s + 1; k < 8; k++) {
        if (pat[k] === 0x10) holdSteps++;
        else break;
      }
      const voiced = [];
      if (cmd & 0x01) voiced.push(notes[0] + (cmd & 0x08 ? 12 : 0));
      if (cmd & 0x02) voiced.push(notes[1]);
      if (cmd & 0x04) voiced.push(notes[2]);
      const t = now + s * stepDur;
      voiced.forEach((m, vi) => {
        this._triggerChordVoice(spec.chordPatch, m + this.transposeSemitones, t, stepDur * (holdSteps + 0.35), 0.14, pans[vi % 3]);
      });
    }
  }
}

/**
 * Render a list of generated bar records (`{ tokens, styleId }`) to a downloadable
 * 32 kHz 16-bit stereo SNES-style WAV Blob with stereo feedback echo.
 */
export function renderSessionToWavBlob(model, barRecords, transposeSemitones = 0, echoModeId = "hall") {
  const sr = 32000;
  const mode = ECHO_MODES.find((m) => m.id === echoModeId) || ECHO_MODES[1];
  const stepSamps = barRecords.map((b) => Math.round((sr * 30.0) / model.styleMeta[b.styleId].bpm));
  const totalSamps = stepSamps.reduce((a, s) => a + s * 8, 0) + Math.floor(sr * 1.1);

  const dryL = new Float32Array(totalSamps);
  const dryR = new Float32Array(totalSamps);
  const wetL = new Float32Array(totalSamps);
  const wetR = new Float32Array(totalSamps);

  function addNote(pos, durSamps, freq, gainL, gainR, echoAmt, bright, decay) {
    const end = Math.min(totalSamps, pos + durSamps);
    const len = end - pos;
    if (len <= 0) return;
    const fade = Math.min(Math.floor(sr * 0.025), len);
    const twoPiF = (2 * Math.PI * freq) / sr;
    for (let i = 0; i < len; i++) {
      const t = i / sr;
      const ph = twoPiF * i;
      const env = Math.min(1, t / 0.008) * Math.exp(-t * decay) * (i > len - fade ? (len - i) / fade : 1);
      const s = (0.64 * Math.sin(ph) + bright * 0.26 * Math.sin(2 * ph) + bright * 0.14 * Math.sin(3 * ph)) * env;
      const idx = pos + i;
      dryL[idx] += s * gainL;
      dryR[idx] += s * gainR;
      if (echoAmt > 0) {
        wetL[idx] += s * gainL * echoAmt;
        wetR[idx] += s * gainR * echoAmt;
      }
    }
  }

  let noiseSeed = 0x1993;
  function randNoise() {
    noiseSeed = (noiseSeed * 1664525 + 1013904223) >>> 0;
    return ((noiseSeed >>> 16) / 32768) - 1;
  }

  let cursor = 0;
  for (let bi = 0; bi < barRecords.length; bi++) {
    const rec = barRecords[bi];
    const spec = model.styleMeta[rec.styleId];
    const dec = decodeBar(model, rec.tokens, rec.styleId, bi);
    const stLen = stepSamps[bi];
    const dyn = dec.dynScale;

    const lG = (spec.leadVol / 127) * dyn * 0.30;
    const bG = (spec.bassVol / 127) * dyn * 0.30;
    const cG = (spec.chordVol / 127) * dyn * 0.12;
    const dG = (spec.drumVol / 127) * dyn * 0.24;

    for (let s = 0; s < 8; s++) {
      const pos = cursor + s * stLen;

      // Lead
      const lv = dec.leadSteps[s];
      if (lv.act === "note" && lv.midi !== null) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.leadSteps[k].act === "hold"; k++) holds++;
        addNote(pos, Math.floor(stLen * (holds + 0.15)), midiToSdspFreq(model, lv.midi + transposeSemitones), lG * 0.94, lG * 1.06, 0.72, 0.9, 1.5);
      }

      // Bass
      const bv = dec.bassSteps[s];
      if (bv.act === "note" && bv.midi !== null) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.bassSteps[k].act === "hold"; k++) holds++;
        addNote(pos, Math.floor(stLen * (holds + 0.1)), midiToSdspFreq(model, bv.midi + transposeSemitones), bG, bG, 0.08, 0.55, 2.4);
      }

      // Chords / Arp
      const av = dec.arpEvents[s];
      if (!av.hold && av.voiced.length > 0) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.arpEvents[k].hold; k++) holds++;
        const pans = [-0.36, 0.04, 0.36];
        av.voiced.forEach((m, vi) => {
          const p = pans[vi % 3];
          addNote(pos, Math.floor(stLen * (holds + 0.2)), midiToSdspFreq(model, m + transposeSemitones), cG * (1 - p), cG * (1 + p), 0.85, 0.6, 1.8);
        });
      }

      // Drums
      const dm = dec.drumSteps[s];
      if (dm) {
        const dLen = Math.min(totalSamps - pos, Math.floor(sr * 0.2));
        let kickPh = 0;
        let prevN = 0;
        for (let i = 0; i < dLen; i++) {
          const t = i / sr;
          let sample = 0;
          if (dm & 0x01) {
            kickPh += (2 * Math.PI * (48 + 125 * Math.exp(-t * 36))) / sr;
            sample += 0.85 * Math.sin(kickPh) * Math.exp(-t * 16);
          }
          if (dm & 0x02) {
            sample += 0.45 * randNoise() * Math.exp(-t * 20) + 0.32 * Math.sin(2 * Math.PI * 185 * t) * Math.exp(-t * 28);
          }
          if (dm & (0x04 | 0x08)) {
            const n = randNoise();
            const hp = n - prevN;
            prevN = n;
            sample += (dm & 0x08 ? 0.30 * Math.exp(-t * 9) : 0.20 * Math.exp(-t * 58)) * hp;
          }
          if (dm & 0x10) {
            sample += 0.55 * Math.sin(2 * Math.PI * (90 + 85 * Math.exp(-t * 22)) * t) * Math.exp(-t * 14);
          }
          dryL[pos + i] += sample * dG;
          dryR[pos + i] += sample * dG;
        }
      }
    }
    cursor += stLen * 8;
  }

  // Stereo FIR feedback echo
  const refSpec = model.styleMeta[barRecords[0].styleId];
  const delaySamps = Math.max(512, Math.floor(sr * refSpec.echoDelay * 0.042 * mode.delayScale));
  const fb = Math.min(0.68, (refSpec.echoFb / 100.0) * mode.fbScale);
  const evol = Math.min(0.55, (refSpec.echoVol / 95.0) * mode.volScale);

  const echoL = new Float32Array(totalSamps);
  const echoR = new Float32Array(totalSamps);
  if (evol > 0.001) {
    let lpL = 0;
    let lpR = 0;
    for (let i = 0; i < totalSamps; i++) {
      const delIdx = i - delaySamps;
      const inL = wetL[i] + (delIdx >= 0 ? echoR[delIdx] * fb : 0);
      const inR = wetR[i] + (delIdx >= 0 ? echoL[delIdx] * fb : 0);
      lpL = lpL * 0.48 + inL * 0.52;
      lpR = lpR * 0.48 + inR * 0.52;
      echoL[i] = lpL;
      echoR[i] = lpR;
    }
  }

  // Pack 16-bit PCM Stereo WAV
  const dataBytes = totalSamps * 4;
  const buf = new ArrayBuffer(44 + dataBytes);
  const dv = new DataView(buf);
  const writeStr = (off, s) => {
    for (let i = 0; i < s.length; i++) dv.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  dv.setUint32(4, 36 + dataBytes, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); // PCM
  dv.setUint16(22, 2, true); // stereo
  dv.setUint32(24, sr, true);
  dv.setUint32(28, sr * 4, true);
  dv.setUint16(32, 4, true);
  dv.setUint16(34, 16, true);
  writeStr(36, "data");
  dv.setUint32(40, dataBytes, true);

  let outOff = 44;
  for (let i = 0; i < totalSamps; i++) {
    const ml = Math.tanh((dryL[i] + evol * echoL[i]) * 1.15) * 0.90;
    const mr = Math.tanh((dryR[i] + evol * echoR[i]) * 1.15) * 0.90;
    dv.setInt16(outOff, Math.max(-32767, Math.min(32767, Math.round(ml * 32767))), true);
    dv.setInt16(outOff + 2, Math.max(-32767, Math.min(32767, Math.round(mr * 32767))), true);
    outOff += 4;
  }

  return new Blob([buf], { type: "audio/wav" });
}
