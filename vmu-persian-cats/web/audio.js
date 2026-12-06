/**
 * Web Audio API 1-bit Piezo Buzzer Synthesizer for the Sega Dreamcast VMU.
 *
 * Consumes authentic Timer 1 (`T1CNT` / `T1LR` / `T1LC`) hardware events from
 * `LC8670.drainBuzzEvents()` and plays crisp, gentle ceramic-piezo square-wave
 * blips (startup chime, per-tile ascending ticks, completion chime, and HUD toggle chirp).
 */

export class VMUPiezoAudio {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.nextScheduledTime = 0;
    this.lastEventOn = false;
  }

  unlock() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return false;
      this.ctx = new AudioCtx();
    }
    if (this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {});
    }
    return true;
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
  }

  isMuted() {
    return this.muted;
  }

  /**
   * Convert LC8670 Timer 1 reload register (`T1LR`) to audible piezo frequency (Hz).
   * In 600 kHz RC mode (`OCR = $81`), cycle clock is 100 kHz, giving ~1.45–3.2 kHz
   * resonant piezo tones matching the authentic Dreamcast VMU speaker.
   */
  t1lrToFreq(t1lr) {
    const period = Math.max(8, 256 - (t1lr & 0xFF));
    const hz = 100000 / period;
    return Math.max(420, Math.min(4400, hz));
  }

  /**
   * Schedule audible blips from a batch of real Timer 1 emulator events.
   * Caps density during Turbo streaming so rapid blips sound musical rather than harsh.
   */
  processEvents(events, speedMode = 'turbo') {
    if (this.muted || !events || events.length === 0) return;
    if (!this.ctx || this.ctx.state !== 'running') return;

    const now = this.ctx.currentTime;
    // Collect distinct `on` edges (with their T1LR pitch)
    const tones = [];
    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      if (ev.on) {
        const freq = this.t1lrToFreq(ev.t1lr);
        // Deduplicate back-to-back identical pitch updates in the same tick
        if (tones.length === 0 || Math.abs(tones[tones.length - 1].freq - freq) > 12) {
          tones.push({ freq, t1lr: ev.t1lr, cycle: ev.cycle });
        }
      }
    }
    if (tones.length === 0) return;

    // Limit burst count per frame (keep first and last if massive turbo burst)
    let playList = tones;
    if (tones.length > 3) {
      playList = [tones[0], tones[tones.length - 1]];
    }

    const dur = speedMode === 'turbo' ? 0.032 : 0.048;
    const gap = speedMode === 'turbo' ? 0.036 : 0.056;
    let start = Math.max(now + 0.004, this.nextScheduledTime);
    if (start - now > 0.22) {
      // Prevent queue runaway if user mashes buttons
      start = now + 0.004;
    }

    for (let i = 0; i < playList.length; i++) {
      this._playPiezoTone(playList[i].freq, start + i * gap, dur);
    }
    this.nextScheduledTime = start + playList.length * gap;
  }

  _playPiezoTone(freqHz, startTime, duration) {
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    const filter = ctx.createBiquadFilter();
    const gain = ctx.createGain();

    osc.type = 'square';
    osc.frequency.setValueAtTime(freqHz, startTime);

    // Gentle piezo resonance shaping (rolls off harsh ultra-high harmonics)
    filter.type = 'bandpass';
    filter.frequency.setValueAtTime(Math.min(3200, freqHz * 1.15), startTime);
    filter.Q.setValueAtTime(1.1, startTime);

    gain.gain.setValueAtTime(0.0001, startTime);
    gain.gain.linearRampToValueAtTime(0.055, startTime + 0.003);
    gain.gain.exponentialRampToValueAtTime(0.0001, startTime + duration);

    osc.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);

    osc.start(startTime);
    osc.stop(startTime + duration + 0.006);
  }
}
