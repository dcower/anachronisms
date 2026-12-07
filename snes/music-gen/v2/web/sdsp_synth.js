/**
 * Authentic 16-bit SNES Sony S-DSP Web Audio Synthesizer (v2):
 *   - Decodes the real 36.8 KB Multi-Cycle Sony BRR Soundfont (30 instruments:
 *     8 Leads, 8 Basses, 8 Chords/Arps, 6 Studio Drums) with exact attack+loop
 *     sample boundaries (loopStart / loopEnd @ 32 kHz) and hardware ADSR.
 *   - Synthesizes & decodes live per-bar 72-byte SuperFX AI BRR vocal formant /
 *     FM patches directly into looping 128-sample Web Audio buffers for Voice 4.
 *   - Faithful SPC700 expressive articulations: Vibrato, 16th-note Grace Runs,
 *     Exponential Portamento Slide+Swell, and Cathedral Choir Swells.
 *   - 5-Track Mixer (Lead, AI Choir Vox, Chords/Arp, Bass, Drums), S-DSP
 *     Gaussian interpolation low-pass warmth, Stereo FIR Echo, and 32 kHz WAV export.
 */

import {
  ECHO_MODES,
  midiToSdspRate,
  midiToAiBrrRate,
  decodeBrr,
  synthAiBrrPatch,
  decodeBar,
} from "./music_engine.js";

const SDSP_SAMPLE_RATE = 32000;
const TRACK_KEYS = ["lead", "vox", "chords", "bass", "drums"];

/**
 * Fetch and decode the real 36.8 KB Sony S-DSP BRR Soundfont (`spc_brr_data.bin`)
 * and its metadata (`spc_soundfont_meta.json`).
 */
export async function loadSoundfont(
  binUrl = "./rom/out/spc_brr_data.bin",
  metaUrl = "./rom/out/spc_soundfont_meta.json"
) {
  const [binResp, metaResp] = await Promise.all([fetch(binUrl), fetch(metaUrl)]);
  if (!binResp.ok) throw new Error(`Failed to fetch ${binUrl} (HTTP ${binResp.status})`);
  if (!metaResp.ok) throw new Error(`Failed to fetch ${metaUrl} (HTTP ${metaResp.status})`);

  const [binBuf, meta] = await Promise.all([binResp.arrayBuffer(), metaResp.json()]);
  const u8 = new Uint8Array(binBuf);

  const instruments = meta.instruments.map((inst) => {
    const pcm16 = decodeBrr(u8, inst.start_off, inst.end_off);
    const pcmFloat = new Float32Array(pcm16.length);
    for (let i = 0; i < pcm16.length; i++) {
      pcmFloat[i] = pcm16[i] / 16384.0;
    }
    return {
      ...inst,
      pcmFloat,
    };
  });

  return {
    meta,
    bytes: u8.byteLength,
    instruments,
  };
}

function decodeSdspAdsr(adsr1, adsr2) {
  const ar = adsr1 & 0x0f;
  const dr = (adsr1 >> 4) & 0x07;
  const sl = (adsr2 >> 5) & 0x07;
  const sr = adsr2 & 0x1f;

  // Map hardware S-DSP attack rate (11..15) to smooth natural attack seconds
  const atkMap = { 15: 0.004, 14: 0.014, 13: 0.026, 12: 0.044, 11: 0.068, 10: 0.095 };
  const attackSec = atkMap[ar] ?? 0.055;

  // Map decay rate & sustain level
  const decaySec = dr >= 5 ? 0.14 : dr === 4 ? 0.22 : dr === 3 ? 0.34 : dr === 2 ? 0.52 : 0.85;
  const sustainRatio = Math.max(0.18, (sl + 1) / 8.0);
  const isPluck = sl <= 3 && sr >= 8;

  return { attackSec, decaySec, sustainRatio, isPluck };
}

export class SnesSdspSynth {
  constructor(model, soundfont = null) {
    this.model = model;
    this.soundfont = soundfont;
    this.ctx = null;
    this.gaussianLp = null;
    this.masterGain = null;
    this.compressor = null;
    this.analyser = null;
    this.instBuffers = null; // 30 Web Audio AudioBuffers @ 32 kHz
    this.aiBrrCache = new Map(); // hex -> AudioBuffer (128 samples @ 32 kHz)

    // Stereo S-DSP FIR echo nodes
    this.echoSend = null;
    this.echoReturn = null;
    this.delayL = null;
    this.delayR = null;
    this.fbL = null;
    this.fbR = null;
    this.firL = null;
    this.firR = null;

    // 5-Track Mixer gains
    this.trackGains = { lead: null, vox: null, chords: null, bass: null, drums: null };
    this.muted = { lead: false, vox: false, chords: false, bass: false, drums: false };
    this.solo = { lead: false, vox: false, chords: false, bass: false, drums: false };

    // Live audio controls
    this.echoModeId = "hall";
    this.transposeSemitones = 0;
    this.tempoOverrideBpm = null; // null = follow style's native BPM
    this.currentStyleId = 0;

    // Visual VU envelopes (decayed every animation frame)
    this.vu = { lead: 0, vox: 0, chords: 0, bass: 0, drums: 0 };
    this.activeVoices = [false, false, false, false, false, false, false, false];
    this.voiceExpiry = new Float64Array(8);
    this.activePitches = new Int16Array(8);

    // Held voices for seamless sustain across step & bar boundaries
    this._liveLead = null;
    this._liveBass = null;
    this._liveChords = [];
    this._liveVox = null;
    this._prevLeadRate = null;
    this._currentAiBuffer = null;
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

    // Subtle S-DSP 4-point Gaussian interpolation low-pass warmth (~11.5 kHz)
    this.gaussianLp = ctx.createBiquadFilter();
    this.gaussianLp.type = "lowpass";
    this.gaussianLp.frequency.value = 11500;
    this.gaussianLp.Q.value = 0.55;

    // Master chain: tracks + echo -> gaussianLp -> compressor -> masterGain -> analyser -> destination
    this.compressor = ctx.createDynamicsCompressor();
    this.compressor.threshold.value = -13;
    this.compressor.knee.value = 18;
    this.compressor.ratio.value = 3.5;
    this.compressor.attack.value = 0.004;
    this.compressor.release.value = 0.14;

    this.masterGain = ctx.createGain();
    this.masterGain.gain.value = 0.90;

    this.analyser = ctx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.smoothingTimeConstant = 0.72;

    this.gaussianLp.connect(this.compressor);
    this.compressor.connect(this.masterGain);
    this.masterGain.connect(this.analyser);
    this.analyser.connect(ctx.destination);

    // Per-track buses
    for (const k of TRACK_KEYS) {
      const g = ctx.createGain();
      g.gain.value = 1.0;
      g.connect(this.gaussianLp);
      this.trackGains[k] = g;
    }

    // Sony S-DSP Stereo 8-Tap FIR Echo Bus (cross-coupled ping-pong with warm lowpass)
    this.echoSend = ctx.createGain();
    this.echoSend.gain.value = 1.0;

    this.delayL = ctx.createDelay(0.6);
    this.delayR = ctx.createDelay(0.6);
    this.firL = ctx.createBiquadFilter();
    this.firL.type = "lowpass";
    this.firL.frequency.value = 2550;
    this.firL.Q.value = 0.65;

    this.firR = ctx.createBiquadFilter();
    this.firR.type = "lowpass";
    this.firR.frequency.value = 2350;
    this.firR.Q.value = 0.65;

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

    this.firL.connect(this.fbL);
    this.fbL.connect(this.delayR);
    this.firR.connect(this.fbR);
    this.fbR.connect(this.delayL);

    this.firL.connect(merger, 0, 0);
    this.firR.connect(merger, 0, 1);
    merger.connect(this.echoReturn);
    this.echoReturn.connect(this.gaussianLp);

    // Build all 30 real multi-cycle Sony BRR AudioBuffers @ 32 kHz
    this._buildSoundfontBuffers();

    this.applyMixerGains();
    this.applyEchoProfile(this.currentStyleId);
    return ctx;
  }

  _buildSoundfontBuffers() {
    if (!this.ctx || !this.soundfont) return;
    this.instBuffers = this.soundfont.instruments.map((inst) => {
      const ab = this.ctx.createBuffer(1, inst.pcmFloat.length, SDSP_SAMPLE_RATE);
      ab.getChannelData(0).set(inst.pcmFloat);
      return ab;
    });
  }

  _getAiBrrAudioBuffer(brrBytes) {
    if (!this.ctx || !brrBytes) return null;
    // Key by quick 8-byte header fingerprint + checksum
    let key = "";
    for (let i = 0; i < 72; i += 9) {
      key += brrBytes[i].toString(16).padStart(2, "0");
    }
    key += "_" + brrBytes[1].toString(16) + "_" + brrBytes[19].toString(16) + "_" + brrBytes[64].toString(16);

    const cached = this.aiBrrCache.get(key);
    if (cached) return cached;

    const pcm16 = decodeBrr(brrBytes);
    const ab = this.ctx.createBuffer(1, pcm16.length, SDSP_SAMPLE_RATE);
    const ch = ab.getChannelData(0);
    for (let i = 0; i < pcm16.length; i++) {
      ch[i] = pcm16[i] / 16384.0;
    }
    if (this.aiBrrCache.size > 48) {
      const firstKey = this.aiBrrCache.keys().next().value;
      this.aiBrrCache.delete(firstKey);
    }
    this.aiBrrCache.set(key, ab);
    return ab;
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
    const anySolo = TRACK_KEYS.some((k) => this.solo[k]);
    if (anySolo) return this.solo[track] && !this.muted[track];
    return !this.muted[track];
  }

  applyMixerGains() {
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    for (const k of TRACK_KEYS) {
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

    const baseDelay = Math.max(0.055, spec.echoDelay * 0.042 * mode.delayScale);
    this.delayL.delayTime.setTargetAtTime(baseDelay, now, 0.04);
    this.delayR.delayTime.setTargetAtTime(baseDelay * 1.15, now, 0.04);

    const fb = Math.min(0.74, (spec.echoFb / 118.0) * mode.fbScale);
    const wet = Math.min(0.64, (spec.echoVol / 96.0) * mode.volScale);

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
    if (this._liveVox) {
      this._releaseVoice(this._liveVox, now);
      this._liveVox = null;
    }
    for (const ch of this._liveChords) {
      if (ch) this._releaseVoice(ch, now);
    }
    this._liveChords = [];
    this._prevLeadRate = null;
    this.activeVoices.fill(false);
    for (const k of TRACK_KEYS) this.vu[k] = 0;
  }

  _releaseVoice(handle, time, relSec = 0.032) {
    if (!handle || !this.ctx) return;
    try {
      const g = handle.env.gain;
      g.cancelScheduledValues(time);
      g.setValueAtTime(Math.max(0.0001, handle.peakGain * 0.55), time);
      g.exponentialRampToValueAtTime(0.0001, time + relSec);
      for (const node of handle.nodes) {
        node.stop(time + relSec + 0.018);
      }
    } catch (_) {
      // ignore already-stopped node
    }
  }

  /**
   * Schedule one eighth-note step (`stepIdx` in 0..7) of a decoded v2 bar at exact Web Audio `time`.
   */
  scheduleStep(decBar, stepIdx, time, stepDur) {
    const ctx = this.ensureContext();
    if (!ctx || !this.instBuffers) return;

    const spec = this.model.styleMeta[decBar.styleId];
    if (stepIdx === 0) {
      this.applyEchoProfile(decBar.styleId);
      this._currentAiBuffer = this._getAiBrrAudioBuffer(decBar.aiBrrBytes);
    }

    const dynScale = decBar.dynScale;
    const leadGain = (spec.leadVol / 127) * dynScale * 0.31;
    const bassGain = (spec.bassVol / 127) * dynScale * 0.34;
    const chordGain = (spec.chordVol / 127) * dynScale * 0.175;
    const voxGain = (spec.leadVol / 127) * dynScale * 0.21;
    const drumGain = (spec.drumVol / 127) * dynScale * 0.34;

    const beatExpr = decBar.leadExpr[stepIdx >> 1]; // 0=STR, 1=VIB, 2=GRACE_RUN, 3=SLIDE_SWELL

    // ---- 1. Voice 0: Expressive Multi-Cycle BRR Lead ----
    const leadEv = decBar.leadSteps[stepIdx];
    if (leadEv.act === "note" && leadEv.midi !== null) {
      if (this._liveLead) {
        this._releaseVoice(this._liveLead, time, 0.022);
      }
      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.leadSteps[k].act === "hold") holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.65);

      // Compute optional 16th-note Grace Run target (even steps 0, 2, 4, 6)
      let graceRate = null;
      let graceRestoreAt = null;
      if (beatExpr === 2 && (stepIdx & 1) === 0) {
        const nextEv = decBar.leadSteps[stepIdx + 1];
        let graceMidi;
        if (nextEv && nextEv.act === "note" && nextEv.midi !== null) {
          const mid = Math.floor((leadEv.midi + nextEv.midi) / 2);
          graceMidi = mid !== leadEv.midi ? mid : leadEv.midi + 2;
        } else {
          graceMidi = leadEv.midi + 2;
        }
        graceRate = midiToSdspRate(this.model, graceMidi + this.transposeSemitones);
        if (nextEv && nextEv.act === "hold") {
          graceRestoreAt = time + stepDur;
        }
      }

      this._liveLead = this._triggerLeadBrr(
        spec.leadPatch,
        leadEv.midi + this.transposeSemitones,
        time,
        dur,
        leadGain,
        beatExpr,
        stepDur,
        graceRate,
        graceRestoreAt
      );
      this._markVoice(0, leadEv.midi, time + stepDur * holdSteps);
      if (this.isTrackAudible("lead")) this.vu.lead = Math.min(1, 0.72 + dynScale * 0.28);
    } else if (leadEv.act === "rest") {
      if (this._liveLead) {
        this._releaseVoice(this._liveLead, time, 0.028);
        this._liveLead = null;
      }
      this._prevLeadRate = null;
    } else if (leadEv.act === "hold" && this._liveLead) {
      this._markVoice(0, this.activePitches[0], time + stepDur);
      if (this.isTrackAudible("lead")) this.vu.lead = Math.max(this.vu.lead, 0.48);
    }

    // ---- 2. Voice 1: Multi-Cycle BRR Bass (SRCN 8..15) ----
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
      this._liveBass = this._triggerSampleVoice(
        8 + (spec.bassPatch & 7),
        bassEv.midi + this.transposeSemitones,
        time,
        dur,
        bassGain,
        0.0,
        this.trackGains.bass,
        0.08
      );
      this._markVoice(1, bassEv.midi, time + stepDur * holdSteps);
      if (this.isTrackAudible("bass")) this.vu.bass = Math.min(1, 0.76 + dynScale * 0.24);
    } else if (bassEv.act === "rest") {
      if (this._liveBass) {
        this._releaseVoice(this._liveBass, time, 0.02);
        this._liveBass = null;
      }
    } else if (bassEv.act === "hold" && this._liveBass) {
      this._markVoice(1, this.activePitches[1], time + stepDur);
      if (this.isTrackAudible("bass")) this.vu.bass = Math.max(this.vu.bass, 0.44);
    }

    // ---- 3. Voices 2–3 (+ V4 when Choir OFF): Multi-Cycle BRR Chords / Arp (SRCN 16..23) ----
    const arpEv = decBar.arpEvents[stepIdx];
    const choirActive = decBar.aiVoiceRole !== 0;
    if (arpEv.rest) {
      for (const ch of this._liveChords) this._releaseVoice(ch, time, 0.04);
      this._liveChords = [];
    } else if (!arpEv.hold && arpEv.voiced.length > 0) {
      for (const ch of this._liveChords) this._releaseVoice(ch, time, 0.06);
      this._liveChords = [];

      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.arpEvents[k].hold) holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.45);
      // Mirror spc_driver.asm voice packing: 2 voices (V2/V3) when Choir active, 3 when Choir off
      let chosenNotes = arpEv.voiced;
      if (choirActive && chosenNotes.length === 3) {
        chosenNotes = [chosenNotes[0], chosenNotes[2]];
      }
      const pans = chosenNotes.length === 2 ? [-0.36, 0.36] : [-0.40, 0.04, 0.40];
      chosenNotes.forEach((midi, vi) => {
        const handle = this._triggerSampleVoice(
          16 + (spec.chordPatch & 7),
          midi + this.transposeSemitones,
          time,
          dur,
          chordGain,
          pans[vi % pans.length],
          this.trackGains.chords,
          0.86
        );
        this._liveChords.push(handle);
        this._markVoice(2 + (vi % 3), midi, time + stepDur * holdSteps);
      });
      if (this.isTrackAudible("chords")) this.vu.chords = Math.min(1, 0.56 + chosenNotes.length * 0.14);
    } else if (arpEv.hold && this._liveChords.length > 0) {
      for (let vi = 0; vi < this._liveChords.length && vi < 3; vi++) {
        this._markVoice(2 + vi, this.activePitches[2 + vi], time + stepDur);
      }
      if (this.isTrackAudible("chords")) this.vu.chords = Math.max(this.vu.chords, 0.38);
    }

    // ---- 4. Voice 4: Live SuperFX-Synthesized 72-Byte AI BRR Choir / Timbre ----
    const voxEv = decBar.choirSteps[stepIdx];
    if (voxEv.act === "off") {
      if (this._liveVox) {
        this._releaseVoice(this._liveVox, time, 0.055);
        this._liveVox = null;
      }
    } else if (voxEv.act === "note" && voxEv.midi !== null) {
      if (this._liveVox) {
        this._releaseVoice(this._liveVox, time, 0.05);
      }
      let holdSteps = 1;
      for (let k = stepIdx + 1; k < 8; k++) {
        if (decBar.choirSteps[k].act === "hold") holdSteps++;
        else break;
      }
      const dur = stepDur * (holdSteps + 0.55);
      this._liveVox = this._triggerAiBrrVoice(
        this._currentAiBuffer,
        voxEv.midi + this.transposeSemitones,
        time,
        dur,
        voxGain,
        !!voxEv.swell
      );
      this._markVoice(4, voxEv.midi, time + stepDur * holdSteps);
      if (this.isTrackAudible("vox")) this.vu.vox = Math.min(1, 0.68 + dynScale * 0.28);
    } else if (voxEv.act === "hold" && this._liveVox) {
      this._markVoice(4, this.activePitches[4], time + stepDur);
      if (this.isTrackAudible("vox")) this.vu.vox = Math.max(this.vu.vox, 0.46);
    }

    // ---- 5. Voices 5–7: 6 Studio One-Shot BRR Percussion Samples (SRCN 24..29) ----
    const dmask = decBar.drumSteps[stepIdx];
    if (dmask) {
      this._triggerDrumsBrr(dmask, time, drumGain);
      if (dmask & 0x01) this._markVoice(5, 36, time + 0.14);
      if (dmask & (0x02 | 0x10 | 0x20)) this._markVoice(6, 40, time + 0.14);
      if (dmask & (0x04 | 0x08)) this._markVoice(7, 46, time + (dmask & 0x08 ? 0.25 : 0.07));
      if (this.isTrackAudible("drums")) {
        const punch =
          (dmask & 0x01 ? 0.46 : 0) +
          (dmask & 0x02 ? 0.42 : 0) +
          (dmask & 0x08 ? 0.36 : dmask & 0x20 ? 0.28 : 0.18);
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
    for (const k of TRACK_KEYS) {
      this.vu[k] *= rate;
    }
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

  _triggerLeadBrr(patchIdx, midi, time, dur, gain, expr, stepDur, graceRate, graceRestoreAt) {
    const ctx = this.ctx;
    const srcn = patchIdx & 7;
    const inst = this.soundfont.instruments[srcn];
    const buf = this.instBuffers[srcn];
    const adsr = decodeSdspAdsr(inst.adsr1, inst.adsr2);

    const targetRate = midiToSdspRate(this.model, midi);
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.loop = true;
    src.loopStart = inst.attack_samples / SDSP_SAMPLE_RATE;
    src.loopEnd = inst.total_samples / SDSP_SAMPLE_RATE;

    const nodes = [src];

    // Expressive SLIDE_SWELL: smooth exponential portamento glide from previous pitch (or -2 st)
    if (expr === 3) {
      const startRate = this._prevLeadRate || targetRate * 0.8909;
      src.playbackRate.setValueAtTime(Math.max(0.05, startRate), time);
      src.playbackRate.exponentialRampToValueAtTime(targetRate, time + Math.min(0.085, stepDur * 0.44));
    } else {
      src.playbackRate.setValueAtTime(targetRate, time);
    }
    this._prevLeadRate = targetRate;

    // Expressive GRACE_RUN: 16th-note passing/grace ornament halfway through beat
    if (graceRate !== null) {
      const gTime = time + stepDur * 0.5;
      src.playbackRate.setValueAtTime(targetRate, Math.max(time, gTime - 0.004));
      src.playbackRate.exponentialRampToValueAtTime(graceRate, gTime + 0.012);
      if (graceRestoreAt !== null) {
        src.playbackRate.setValueAtTime(graceRate, graceRestoreAt - 0.004);
        src.playbackRate.exponentialRampToValueAtTime(targetRate, graceRestoreAt + 0.012);
      }
    }

    // Expressive VIBRATO: delayed ~5.2 Hz subtle pitch LFO kicking in ~110 ms after attack
    if (expr === 1) {
      const lfo = ctx.createOscillator();
      const lfoGain = ctx.createGain();
      lfo.type = "sine";
      lfo.frequency.value = 5.2;
      lfoGain.gain.setValueAtTime(0, time);
      lfoGain.gain.setValueAtTime(0, time + 0.11);
      lfoGain.gain.linearRampToValueAtTime(18, time + 0.24); // ±18 cents concert vibrato
      lfo.connect(lfoGain);
      lfoGain.connect(src.detune);
      lfo.start(time);
      nodes.push(lfo);
    }

    const env = ctx.createGain();
    const atk = expr === 3 ? Math.max(adsr.attackSec, 0.036) : adsr.attackSec;
    env.gain.setValueAtTime(0.0001, time);
    if (expr === 3) {
      env.gain.linearRampToValueAtTime(gain * 0.72, time + atk);
      env.gain.linearRampToValueAtTime(gain * 1.06, time + Math.min(dur, stepDur * 0.75));
    } else {
      env.gain.linearRampToValueAtTime(gain, time + atk);
    }
    const sustGain = Math.max(0.0002, gain * (adsr.isPluck ? 0.34 : adsr.sustainRatio));
    env.gain.exponentialRampToValueAtTime(sustGain, time + Math.max(atk + 0.06, dur));
    env.gain.exponentialRampToValueAtTime(0.0001, time + dur + 0.09);

    const pan = ctx.createStereoPanner();
    pan.pan.value = 0.09; // Slightly right to balance AI Choir on left

    src.connect(env);
    env.connect(pan);
    pan.connect(this.trackGains.lead);

    const send = ctx.createGain();
    send.gain.value = 0.74;
    pan.connect(send);
    send.connect(this.echoSend);

    src.start(time);
    for (const n of nodes) n.stop(time + dur + 0.14);
    return { nodes, env, peakGain: gain };
  }

  _triggerSampleVoice(srcn, midi, time, dur, gain, panVal, destBus, echoSendAmt) {
    const ctx = this.ctx;
    const inst = this.soundfont.instruments[srcn];
    const buf = this.instBuffers[srcn];
    const adsr = decodeSdspAdsr(inst.adsr1, inst.adsr2);

    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.loop = !!inst.loop;
    if (inst.loop) {
      src.loopStart = inst.attack_samples / SDSP_SAMPLE_RATE;
      src.loopEnd = inst.total_samples / SDSP_SAMPLE_RATE;
    }
    src.playbackRate.setValueAtTime(midiToSdspRate(this.model, midi), time);

    const env = ctx.createGain();
    const tail = adsr.isPluck ? Math.min(dur + 0.12, 0.42) : dur;
    env.gain.setValueAtTime(0.0001, time);
    env.gain.linearRampToValueAtTime(gain, time + adsr.attackSec);
    env.gain.exponentialRampToValueAtTime(
      Math.max(0.0002, gain * (adsr.isPluck ? 0.22 : adsr.sustainRatio)),
      time + Math.max(adsr.attackSec + 0.05, tail)
    );
    env.gain.exponentialRampToValueAtTime(0.0001, time + tail + 0.08);

    const pan = ctx.createStereoPanner();
    pan.pan.value = panVal;

    src.connect(env);
    env.connect(pan);
    pan.connect(destBus);

    if (echoSendAmt > 0) {
      const send = ctx.createGain();
      send.gain.value = echoSendAmt;
      pan.connect(send);
      send.connect(this.echoSend);
    }

    src.start(time);
    src.stop(time + tail + 0.12);
    return { nodes: [src], env, peakGain: gain };
  }

  _triggerAiBrrVoice(aiBuffer, midi, time, dur, gain, isSwell = false) {
    const ctx = this.ctx;
    if (!aiBuffer) return null;

    const rate = midiToAiBrrRate(this.model, midi);

    // Primary Voice 4 BRR + subtle stereo chorus twin for lush cathedral vocal halo
    const src1 = ctx.createBufferSource();
    src1.buffer = aiBuffer;
    src1.loop = true;
    src1.loopStart = 0;
    src1.loopEnd = aiBuffer.duration;
    src1.playbackRate.setValueAtTime(rate, time);

    const src2 = ctx.createBufferSource();
    src2.buffer = aiBuffer;
    src2.loop = true;
    src2.loopStart = 0;
    src2.loopEnd = aiBuffer.duration;
    src2.playbackRate.setValueAtTime(rate * 1.0036, time);

    // Gentle vocal shimmer vibrato on sustained choir
    const lfo = ctx.createOscillator();
    const lfoGain = ctx.createGain();
    lfo.frequency.value = 4.6;
    lfoGain.gain.setValueAtTime(0, time);
    lfoGain.gain.linearRampToValueAtTime(9.5, time + 0.22);
    lfo.connect(lfoGain);
    lfoGain.connect(src1.detune);
    lfo.start(time);

    const pan1 = ctx.createStereoPanner();
    pan1.pan.value = -0.22;
    const pan2 = ctx.createStereoPanner();
    pan2.pan.value = 0.14;
    const g2 = ctx.createGain();
    g2.gain.value = 0.42;

    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, time);
    if (isSwell) {
      // Cathedral Choir Swell crescendo
      env.gain.linearRampToValueAtTime(gain * 0.46, time + 0.08);
      env.gain.linearRampToValueAtTime(gain * 1.08, time + Math.max(0.18, dur * 0.85));
    } else {
      env.gain.linearRampToValueAtTime(gain, time + 0.048);
      env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain * 0.84), time + Math.max(0.12, dur));
    }
    env.gain.exponentialRampToValueAtTime(0.0001, time + dur + 0.14);

    src1.connect(pan1);
    pan1.connect(env);
    src2.connect(g2);
    g2.connect(pan2);
    pan2.connect(env);

    env.connect(this.trackGains.vox);

    // Generous stereo echo halo on AI Vocal Choir
    const send = ctx.createGain();
    send.gain.value = 0.96;
    env.connect(send);
    send.connect(this.echoSend);

    src1.start(time);
    src2.start(time);
    const stopAt = time + dur + 0.18;
    src1.stop(stopAt);
    src2.stop(stopAt);
    lfo.stop(stopAt);
    return { nodes: [src1, src2, lfo], env, peakGain: gain };
  }

  _triggerDrumsBrr(mask, time, gain) {
    const fireOneShot = (srcn, volMul, panVal, echoAmt) => {
      const ctx = this.ctx;
      const buf = this.instBuffers[srcn];
      if (!buf) return;
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.loop = false;
      src.playbackRate.value = 1.0;

      const g = ctx.createGain();
      g.gain.value = gain * volMul;

      const pan = ctx.createStereoPanner();
      pan.pan.value = panVal;

      src.connect(g);
      g.connect(pan);
      pan.connect(this.trackGains.drums);

      if (echoAmt > 0) {
        const send = ctx.createGain();
        send.gain.value = echoAmt;
        pan.connect(send);
        send.connect(this.echoSend);
      }

      src.start(time);
    };

    if (mask & 0x01) fireOneShot(24, 1.08, 0.0, 0.0);    // Kick
    if (mask & 0x02) fireOneShot(25, 0.96, -0.06, 0.24); // Snare
    if (mask & 0x04) fireOneShot(26, 0.68, 0.14, 0.18);  // Closed Hat
    if (mask & 0x08) fireOneShot(27, 0.88, 0.16, 0.45);  // Crash
    if (mask & 0x10) fireOneShot(28, 0.92, -0.10, 0.22); // Tom
    if (mask & 0x20) fireOneShot(29, 0.72, 0.10, 0.30);  // Rimshot + Shaker
  }

  /**
   * Audition any of the 8 AI_TIMBRE_VOWEL patches live through Web Audio!
   * Forges the 72-byte Sony BRR via SuperFX Engine B, decodes its 128 samples,
   * and plays a lush 3-note choral voicing through the S-DSP echo bus.
   */
  auditionAiTimbre(timbreId, barIdx = 0, styleId = this.currentStyleId) {
    const ctx = this.ensureContext();
    if (!ctx) return null;
    this.applyEchoProfile(styleId);

    const brrBytes = synthAiBrrPatch(this.model, timbreId, barIdx);
    const aiBuf = this._getAiBrrAudioBuffer(brrBytes);
    const now = ctx.currentTime + 0.02;

    // Lush Cadd9 vocal triad (C4, G4, D5)
    const chord = [60, 67, 74];
    chord.forEach((midi, i) => {
      this._triggerAiBrrVoice(aiBuf, midi + this.transposeSemitones, now + i * 0.035, 0.95, 0.16, false);
    });
    return brrBytes;
  }

  /**
   * Audition a 1-bar Chord + Arp pattern using the real multi-cycle BRR Soundfont.
   */
  previewChordArp(chordId, arpMode, styleId = this.currentStyleId) {
    const ctx = this.ensureContext();
    if (!ctx || !this.instBuffers) return;
    this.applyEchoProfile(styleId);

    const spec = this.model.styleMeta[styleId];
    const stepDur = 30.0 / spec.bpm;
    const now = ctx.currentTime + 0.02;
    const pat = this.model.arpPatterns[arpMode];
    const notes = this.model.chordNotes[chordId];
    const rootPc = this.model.chordRootPc[chordId];
    const bassMidi = 40 + ((rootPc - 4 + 12) % 12); // E2..Eb3
    const pans = [-0.4, 0.05, 0.4];

    // Root bass anchor on beat 1
    this._triggerSampleVoice(
      8 + (spec.bassPatch & 7),
      bassMidi + this.transposeSemitones,
      now,
      stepDur * 3.8,
      0.26,
      0.0,
      this.trackGains.bass,
      0.08
    );

    for (let s = 0; s < 8; s++) {
      const cmd = pat[s];
      if (cmd === 0x10 || cmd === 0x00) continue;
      let holdSteps = 1;
      for (let k = s + 1; k < 8; k++) {
        if (pat[k] === 0x10) holdSteps++;
        else break;
      }
      const oct = cmd & 0x08 ? 12 : 0;
      const voiced = [];
      if (cmd & 0x01) voiced.push(notes[0] + oct);
      if (cmd & 0x02) voiced.push(notes[1] + oct);
      if (cmd & 0x04) voiced.push(notes[2] + oct);
      const t = now + s * stepDur;
      voiced.forEach((m, vi) => {
        this._triggerSampleVoice(
          16 + (spec.chordPatch & 7),
          m + this.transposeSemitones,
          t,
          stepDur * (holdSteps + 0.35),
          0.18,
          pans[vi % 3],
          this.trackGains.chords,
          0.86
        );
      });
    }
  }
}

/**
 * Render a list of generated v2 bar records (`{ tokens, styleId, barIndex, arcIdx }`)
 * to a downloadable 32 kHz 16-bit stereo WAV Blob using the real decoded 30-instrument
 * BRR Soundfont AND live per-bar 72-byte AI BRR vocal patches!
 */
export function renderSessionToWavBlob(
  model,
  soundfont,
  barRecords,
  transposeSemitones = 0,
  echoModeId = "hall"
) {
  const sr = SDSP_SAMPLE_RATE;
  const mode = ECHO_MODES.find((m) => m.id === echoModeId) || ECHO_MODES[1];
  const stepSamps = barRecords.map((b) => Math.round((sr * 30.0) / model.styleMeta[b.styleId].bpm));
  const totalSamps = stepSamps.reduce((a, s) => a + s * 8, 0) + Math.floor(sr * 1.25);

  const dryL = new Float32Array(totalSamps);
  const dryR = new Float32Array(totalSamps);
  const wetL = new Float32Array(totalSamps);
  const wetR = new Float32Array(totalSamps);

  function mixLoopedPcm(
    pcm,
    loopStart,
    pos,
    durSamps,
    rate,
    gainL,
    gainR,
    echoAmt,
    atkSec,
    decayExp,
    opts = {}
  ) {
    const end = Math.min(totalSamps, pos + durSamps);
    const len = end - pos;
    if (len <= 0 || !pcm || pcm.length === 0) return;

    const loopLen = Math.max(1, pcm.length - loopStart);
    const atkSamps = Math.max(1, Math.floor(sr * atkSec));
    const fadeSamps = Math.min(Math.floor(sr * 0.03), len);
    const vibDepth = opts.vibrato ? 0.010 : 0;
    const vibDelaySamps = Math.floor(sr * 0.11);
    const slideFrom = opts.slideFromRate || null;
    const slideLen = Math.floor(sr * 0.08);
    const isSwell = !!opts.swell;

    let phase = 0;
    for (let i = 0; i < len; i++) {
      let curRate = rate;
      if (slideFrom !== null && i < slideLen) {
        const u = i / slideLen;
        curRate = slideFrom * Math.pow(rate / slideFrom, u);
      }
      if (vibDepth > 0 && i > vibDelaySamps) {
        const ramp = Math.min(1, (i - vibDelaySamps) / (sr * 0.12));
        curRate *= 1 + vibDepth * ramp * Math.sin((2 * Math.PI * 5.2 * i) / sr);
      }
      if (opts.graceAt && i >= opts.graceAt && (!opts.graceEnd || i < opts.graceEnd)) {
        curRate = opts.graceRate;
      }

      const idx0 = Math.floor(phase);
      const frac = phase - idx0;
      const i0 = idx0 < pcm.length ? idx0 : loopStart + ((idx0 - loopStart) % loopLen);
      const nextRaw = i0 + 1;
      const i1 = nextRaw < pcm.length ? nextRaw : loopStart + ((nextRaw - loopStart) % loopLen);
      const raw = pcm[i0] + (pcm[i1] - pcm[i0]) * frac;

      let env = i < atkSamps ? i / atkSamps : Math.exp(-((i - atkSamps) / sr) * decayExp);
      if (isSwell) {
        env *= 0.45 + 0.65 * (i / len);
      }
      if (i > len - fadeSamps) {
        env *= (len - i) / fadeSamps;
      }

      const s = raw * env;
      const outI = pos + i;
      dryL[outI] += s * gainL;
      dryR[outI] += s * gainR;
      if (echoAmt > 0) {
        wetL[outI] += s * gainL * echoAmt;
        wetR[outI] += s * gainR * echoAmt;
      }

      phase += curRate;
      if (phase >= pcm.length) {
        phase = loopStart + ((phase - loopStart) % loopLen);
      }
    }
  }

  function mixOneShot(srcn, pos, gainL, gainR, echoAmt) {
    const inst = soundfont?.instruments[srcn];
    if (!inst) return;
    const pcm = inst.pcmFloat;
    const len = Math.min(pcm.length, totalSamps - pos);
    for (let i = 0; i < len; i++) {
      const s = pcm[i];
      const outI = pos + i;
      dryL[outI] += s * gainL;
      dryR[outI] += s * gainR;
      if (echoAmt > 0) {
        wetL[outI] += s * gainL * echoAmt;
        wetR[outI] += s * gainR * echoAmt;
      }
    }
  }

  let cursor = 0;
  let prevLeadRate = null;

  for (let bi = 0; bi < barRecords.length; bi++) {
    const rec = barRecords[bi];
    const spec = model.styleMeta[rec.styleId];
    const barIdx = rec.barIndex ?? bi;
    const arcIdx = rec.arcIdx ?? (barIdx & 15);
    const dec = decodeBar(model, rec.tokens, rec.styleId, barIdx, arcIdx);
    const stLen = stepSamps[bi];
    const dyn = dec.dynScale;

    const lG = (spec.leadVol / 127) * dyn * 0.34;
    const bG = (spec.bassVol / 127) * dyn * 0.36;
    const cG = (spec.chordVol / 127) * dyn * 0.19;
    const vG = (spec.leadVol / 127) * dyn * 0.24;
    const dG = (spec.drumVol / 127) * dyn * 0.36;

    const leadInst = soundfont.instruments[spec.leadPatch & 7];
    const bassInst = soundfont.instruments[8 + (spec.bassPatch & 7)];
    const chordInst = soundfont.instruments[16 + (spec.chordPatch & 7)];
    const leadAdsr = decodeSdspAdsr(leadInst.adsr1, leadInst.adsr2);
    const bassAdsr = decodeSdspAdsr(bassInst.adsr1, bassInst.adsr2);
    const chordAdsr = decodeSdspAdsr(chordInst.adsr1, chordInst.adsr2);

    // Live 72-byte AI BRR patch decoded for this bar
    const aiFloat = new Float32Array(dec.aiPcm128.length);
    for (let i = 0; i < dec.aiPcm128.length; i++) aiFloat[i] = dec.aiPcm128[i] / 16384.0;

    for (let s = 0; s < 8; s++) {
      const pos = cursor + s * stLen;
      const expr = dec.leadExpr[s >> 1];

      // Lead
      const lv = dec.leadSteps[s];
      if (lv.act === "note" && lv.midi !== null) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.leadSteps[k].act === "hold"; k++) holds++;
        const rate = midiToSdspRate(model, lv.midi + transposeSemitones);
        const opts = {
          vibrato: expr === 1,
          slideFromRate: expr === 3 ? prevLeadRate || rate * 0.8909 : null,
        };
        if (expr === 2 && (s & 1) === 0) {
          const nextEv = dec.leadSteps[s + 1];
          let gMidi = lv.midi + 2;
          if (nextEv && nextEv.act === "note" && nextEv.midi !== null) {
            const mid = Math.floor((lv.midi + nextEv.midi) / 2);
            if (mid !== lv.midi) gMidi = mid;
          }
          opts.graceAt = Math.floor(stLen * 0.5);
          opts.graceEnd = nextEv && nextEv.act === "hold" ? stLen : null;
          opts.graceRate = midiToSdspRate(model, gMidi + transposeSemitones);
        }
        prevLeadRate = rate;
        mixLoopedPcm(
          leadInst.pcmFloat,
          leadInst.attack_samples,
          pos,
          Math.floor(stLen * (holds + 0.25)),
          rate,
          lG * 0.92,
          lG * 1.06,
          0.74,
          leadAdsr.attackSec,
          leadAdsr.isPluck ? 3.2 : 0.75,
          opts
        );
      } else if (lv.act === "rest") {
        prevLeadRate = null;
      }

      // Bass
      const bv = dec.bassSteps[s];
      if (bv.act === "note" && bv.midi !== null) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.bassSteps[k].act === "hold"; k++) holds++;
        mixLoopedPcm(
          bassInst.pcmFloat,
          bassInst.attack_samples,
          pos,
          Math.floor(stLen * (holds + 0.15)),
          midiToSdspRate(model, bv.midi + transposeSemitones),
          bG,
          bG,
          0.08,
          bassAdsr.attackSec,
          bassAdsr.isPluck ? 4.2 : 1.1
        );
      }

      // Chords / Arp
      const av = dec.arpEvents[s];
      if (!av.hold && av.voiced.length > 0) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.arpEvents[k].hold; k++) holds++;
        const notes = dec.aiVoiceRole !== 0 && av.voiced.length === 3
          ? [av.voiced[0], av.voiced[2]]
          : av.voiced;
        const pans = notes.length === 2 ? [-0.34, 0.34] : [-0.36, 0.04, 0.36];
        notes.forEach((m, vi) => {
          const p = pans[vi % pans.length];
          mixLoopedPcm(
            chordInst.pcmFloat,
            chordInst.attack_samples,
            pos,
            Math.floor(stLen * (holds + 0.25)),
            midiToSdspRate(model, m + transposeSemitones),
            cG * (1 - p),
            cG * (1 + p),
            0.86,
            chordAdsr.attackSec,
            chordAdsr.isPluck ? 3.8 : 0.85
          );
        });
      }

      // Live Voice 4 AI BRR Choir
      const vv = dec.choirSteps[s];
      if (vv.act === "note" && vv.midi !== null) {
        let holds = 1;
        for (let k = s + 1; k < 8 && dec.choirSteps[k].act === "hold"; k++) holds++;
        mixLoopedPcm(
          aiFloat,
          0,
          pos,
          Math.floor(stLen * (holds + 0.35)),
          midiToAiBrrRate(model, vv.midi + transposeSemitones),
          vG * 1.06,
          vG * 0.90,
          0.95,
          0.048,
          0.55,
          { swell: !!vv.swell, vibrato: true }
        );
      }

      // Studio Percussion (6 BRR one-shots)
      const dm = dec.drumSteps[s];
      if (dm) {
        if (dm & 0x01) mixOneShot(24, pos, dG * 1.05, dG * 1.05, 0.0);
        if (dm & 0x02) mixOneShot(25, pos, dG * 0.96, dG * 0.88, 0.24);
        if (dm & 0x04) mixOneShot(26, pos, dG * 0.56, dG * 0.70, 0.18);
        if (dm & 0x08) mixOneShot(27, pos, dG * 0.72, dG * 0.92, 0.45);
        if (dm & 0x10) mixOneShot(28, pos, dG * 0.92, dG * 0.84, 0.22);
        if (dm & 0x20) mixOneShot(29, pos, dG * 0.68, dG * 0.74, 0.30);
      }
    }
    cursor += stLen * 8;
  }

  // Stereo FIR feedback echo
  const refSpec = model.styleMeta[barRecords[0].styleId];
  const delaySamps = Math.max(512, Math.floor(sr * refSpec.echoDelay * 0.042 * mode.delayScale));
  const fb = Math.min(0.68, (refSpec.echoFb / 108.0) * mode.fbScale);
  const evol = Math.min(0.55, (refSpec.echoVol / 96.0) * mode.volScale);

  const echoL = new Float32Array(totalSamps);
  const echoR = new Float32Array(totalSamps);
  if (evol > 0.001) {
    let lpL = 0;
    let lpR = 0;
    for (let i = 0; i < totalSamps; i++) {
      const delIdx = i - delaySamps;
      const inL = wetL[i] + (delIdx >= 0 ? echoR[delIdx] * fb : 0);
      const inR = wetR[i] + (delIdx >= 0 ? echoL[delIdx] * fb : 0);
      lpL = lpL * 0.52 + inL * 0.48;
      lpR = lpR * 0.52 + inR * 0.48;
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
  dv.setUint16(20, 1, true);
  dv.setUint16(22, 2, true);
  dv.setUint32(24, sr, true);
  dv.setUint32(28, sr * 4, true);
  dv.setUint16(32, 4, true);
  dv.setUint16(34, 16, true);
  writeStr(36, "data");
  dv.setUint32(40, dataBytes, true);

  let outOff = 44;
  for (let i = 0; i < totalSamps; i++) {
    const ml = Math.tanh((dryL[i] + evol * echoL[i]) * 1.12) * 0.90;
    const mr = Math.tanh((dryR[i] + evol * echoR[i]) * 1.12) * 0.90;
    dv.setInt16(outOff, Math.max(-32767, Math.min(32767, Math.round(ml * 32767))), true);
    dv.setInt16(outOff + 2, Math.max(-32767, Math.min(32767, Math.round(mr * 32767))), true);
    outOff += 4;
  }

  return new Blob([buf], { type: "audio/wav" });
}
