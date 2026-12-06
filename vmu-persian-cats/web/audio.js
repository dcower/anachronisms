// Synced from shared/vmu/audio.js — edit there and run: uv run shared/sync.py
/**
 * Web Audio API 1-bit Piezo Buzzer & Live Bytebeat Synthesizer for Dreamcast VMU.
 *
 * Drives both authentic Timer-1 (`T1CNT` / `T1LR` / `T1LC`) modes from the
 * emulated Sanyo LC8670:
 *   1. Discrete Hardware Blips: crisp short ceramic-piezo square-wave chirps
 *      for startup chimes, streaming clicks, completion chimes, and UI chirps
 *      (`vmu-ssm-512b`, `vmu-persian-cats`, `vmu-ai-bytecode`).
 *   2. Continuous Piezo Bytebeat: smoothly modulates a ceramic-filtered square
 *      wave whenever a live shader updates `T1LR` each frame (`vmu-ai-bytecode`).
 */

export class VMUPiezoAudio {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.unlocked = false;
    this.nextBlipTime = 0;

    // Continuous Bytebeat voice nodes (lazily created when syncContinuousBytebeat is used)
    this.bbOsc = null;
    this.bbFilter = null;
    this.bbGain = null;
    this.bbPlaying = false;
    this.lastFreqHz = 0;

    // Stop continuous audio cleanly if tab goes into background
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) this.silenceBytebeat();
      });
    }
  }

  unlock() {
    if (typeof window === 'undefined') return false;
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return false;
      this.ctx = new AudioCtx();
    }
    if (this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {});
    }
    this.unlocked = true;
    return true;
  }

  _ensureBytebeatVoice() {
    if (!this.ctx || this.bbOsc) return;
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    const filter = ctx.createBiquadFilter();
    const lowpass = ctx.createBiquadFilter();
    const gain = ctx.createGain();

    osc.type = 'square';
    osc.frequency.setValueAtTime(880, ctx.currentTime);

    // Ceramic piezo acoustic shaping: warm resonant body without ear-piercing fizz
    filter.type = 'bandpass';
    filter.frequency.setValueAtTime(1100, ctx.currentTime);
    filter.Q.setValueAtTime(1.15, ctx.currentTime);

    lowpass.type = 'lowpass';
    lowpass.frequency.setValueAtTime(2800, ctx.currentTime);

    gain.gain.setValueAtTime(0.0001, ctx.currentTime);

    osc.connect(filter);
    filter.connect(lowpass);
    lowpass.connect(gain);
    gain.connect(ctx.destination);
    osc.start();

    this.bbOsc = osc;
    this.bbFilter = filter;
    this.bbGain = gain;
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
    if (this.muted) {
      this.silenceBytebeat();
    }
  }

  isMuted() {
    return this.muted;
  }

  /**
   * Convert LC8670 Timer-1 reload register (`T1LR`) to audible piezo frequency (Hz).
   * In 600 kHz RC mode (`OCR = $81`), Timer-1 ticks at 100 kHz; period = 256 - T1LR.
   */
  t1lrToFreq(t1lr) {
    const period = Math.max(8, 256 - (t1lr & 0xFF));
    const hz = 100000 / period;
    return Math.max(360, Math.min(4400, hz));
  }

  /**
   * Update continuous live Bytebeat oscillator from current LC8670 Timer-1 state.
   */
  syncContinuousBytebeat(active, t1lr) {
    if (!this.ctx || this.ctx.state !== 'running') return;
    const hidden = typeof document !== 'undefined' && document.hidden;
    const shouldSound = Boolean(active) && !this.muted && !hidden;

    if (!shouldSound) {
      if (this.bbPlaying && this.bbGain) {
        const now = this.ctx.currentTime;
        this.bbGain.gain.cancelScheduledValues(now);
        this.bbGain.gain.setTargetAtTime(0.0001, now, 0.015);
        this.bbPlaying = false;
      }
      return;
    }

    this._ensureBytebeatVoice();
    if (!this.bbOsc || !this.bbGain || !this.bbFilter) return;

    const now = this.ctx.currentTime;
    const freq = Math.min(3600, this.t1lrToFreq(t1lr));
    if (!this.bbPlaying) {
      this.bbOsc.frequency.cancelScheduledValues(now);
      this.bbOsc.frequency.setValueAtTime(freq, now);
      this.bbFilter.frequency.setValueAtTime(Math.min(2600, freq * 1.15), now);
      this.bbGain.gain.cancelScheduledValues(now);
      this.bbGain.gain.setTargetAtTime(0.042, now, 0.012);
      this.bbPlaying = true;
      this.lastFreqHz = freq;
    } else if (Math.abs(freq - this.lastFreqHz) > 2) {
      // Snappy 10 ms glide: authentic stepped chiptune pitch with zero DC pop
      this.bbOsc.frequency.setTargetAtTime(freq, now, 0.010);
      this.bbFilter.frequency.setTargetAtTime(Math.min(2600, freq * 1.15), now, 0.014);
      this.lastFreqHz = freq;
    }
  }

  silenceBytebeat() {
    if (!this.ctx || !this.bbGain) {
      this.bbPlaying = false;
      return;
    }
    const now = this.ctx.currentTime;
    this.bbGain.gain.cancelScheduledValues(now);
    this.bbGain.gain.setTargetAtTime(0.0001, now, 0.012);
    this.bbPlaying = false;
  }

  /**
   * Schedule audible discrete blips from a batch of real Timer-1 emulator events.
   * Caps density during Turbo streaming so rapid blips sound musical rather than harsh.
   * Continuous live-shader Bytebeat pitch updates (`ev.continuous === true`) are skipped
   * here because they are driven smoothly by `syncContinuousBytebeat()`.
   */
  processEvents(events, speedMode = 'turbo') {
    if (this.muted || !events || events.length === 0) return;
    if (!this.ctx || this.ctx.state !== 'running') return;

    const now = this.ctx.currentTime;
    const blips = [];
    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      if (ev.on && !ev.continuous) {
        const freq = this.t1lrToFreq(ev.t1lr);
        if (blips.length === 0 || Math.abs(blips[blips.length - 1].freq - freq) > 12) {
          blips.push({ freq, t1lr: ev.t1lr, cycle: ev.cycle });
        }
      }
    }
    if (blips.length === 0) return;

    // Limit burst count per frame (keep first and last if massive turbo burst)
    let playList = blips;
    if (blips.length > 3) {
      playList = [blips[0], blips[blips.length - 1]];
    }

    const dur = speedMode === 'turbo' ? 0.030 : 0.046;
    const gap = speedMode === 'turbo' ? 0.034 : 0.054;
    let start = Math.max(now + 0.004, this.nextBlipTime);
    if (start - now > 0.22) {
      // Prevent queue runaway if user mashes buttons
      start = now + 0.004;
    }

    for (let i = 0; i < playList.length; i++) {
      this._playPiezoTone(playList[i].freq, start + i * gap, dur, 0.05);
    }
    this.nextBlipTime = start + playList.length * gap;
  }

  /**
   * Play a single preview note for interactive educational widgets (ignores VMU mute, unlocks audio).
   */
  previewT1lr(t1lr, duration = 0.095) {
    this.unlock();
    if (!this.ctx || this.ctx.state !== 'running') return;
    const freq = this.t1lrToFreq(t1lr);
    this._playPiezoTone(freq, this.ctx.currentTime + 0.005, duration, 0.052);
  }

  _playPiezoTone(freqHz, startTime, duration, peakGain = 0.05) {
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    const filter = ctx.createBiquadFilter();
    const gain = ctx.createGain();

    osc.type = 'square';
    osc.frequency.setValueAtTime(freqHz, startTime);

    // Gentle piezo resonance shaping (rolls off harsh ultra-high harmonics)
    filter.type = 'bandpass';
    filter.frequency.setValueAtTime(Math.min(3200, freqHz * 1.15), startTime);
    filter.Q.setValueAtTime(1.15, startTime);

    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.linearRampToValueAtTime(peakGain, startTime + 0.003);
    gain.gain.exponentialRampToValueAtTime(0.0001, startTime + duration);

    osc.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);

    osc.start(startTime);
    osc.stop(startTime + duration + 0.008);
  }
}
