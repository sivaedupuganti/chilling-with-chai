// Lightweight Web Audio API sound effects (no external audio files needed)

class SoundFX {
  constructor() {
    this.ctx = null;
    this.muted = false;
  }

  init() {
    if (this.muted) return;
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        this.ctx = new AudioCtx();
      }
    }
    if (this.ctx && this.ctx.state === 'suspended') {
      this.ctx.resume().catch(() => {});
    }
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
  }

  playTone(freq, duration = 0.14, type = 'triangle', volume = 0.12, delay = 0) {
    if (this.muted) return;
    this.init();
    if (!this.ctx) return;

    const now = this.ctx.currentTime + delay;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);

    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(volume, now + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.001, now + duration);

    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.start(now);
    osc.stop(now + duration + 0.02);
  }

  join() {
    this.playTone(523.25, 0.1, 'sine', 0.1, 0);
    this.playTone(659.25, 0.14, 'sine', 0.1, 0.07);
  }

  lock() {
    this.playTone(440, 0.08, 'triangle', 0.1, 0);
    this.playTone(587.33, 0.12, 'triangle', 0.09, 0.06);
  }

  roundStart() {
    this.playTone(392.0, 0.12, 'triangle', 0.12, 0);
    this.playTone(523.25, 0.12, 'triangle', 0.12, 0.09);
    this.playTone(659.25, 0.22, 'triangle', 0.13, 0.18);
  }

  reveal() {
    this.playTone(329.63, 0.15, 'sine', 0.1, 0);
    this.playTone(440.0, 0.15, 'sine', 0.11, 0.08);
    this.playTone(554.37, 0.26, 'sine', 0.12, 0.16);
  }

  pairMatch() {
    const notes = [523.25, 659.25, 783.99, 1046.5];
    notes.forEach((n, i) => {
      this.playTone(n, 0.24, 'triangle', 0.13, i * 0.08);
    });
  }

  scored() {
    this.playTone(493.88, 0.14, 'sine', 0.1, 0);
    this.playTone(587.33, 0.2, 'sine', 0.1, 0.1);
  }

  win() {
    const fanfare = [523.25, 659.25, 783.99, 659.25, 1046.5];
    const delays = [0, 0.11, 0.22, 0.34, 0.46];
    fanfare.forEach((freq, i) => {
      this.playTone(freq, i === fanfare.length - 1 ? 0.55 : 0.18, 'triangle', 0.14, delays[i]);
    });
  }

  tick() {
    this.playTone(880, 0.05, 'sine', 0.05, 0);
  }

  rocketLaunch(maxAlt = 500) {
    // Ascending rocket ignition & orbital boost chime!
    const steps = maxAlt >= 850 ? 6 : maxAlt >= 300 ? 4 : 3;
    const baseFreqs = [220, 293.66, 369.99, 440, 554.37, 659.25];
    for (let i = 0; i < steps; i++) {
      this.playTone(baseFreqs[i], 0.16, 'triangle', 0.09, i * 0.1);
    }
  }

  supernovaChime() {
    // Radiant supernova deep-space arpeggio!
    const notes = [587.33, 739.99, 880.0, 1174.66, 1479.98];
    notes.forEach((n, i) => {
      this.playTone(n, 0.28, 'sine', 0.11, i * 0.07);
    });
  }
}

window.soundFX = new SoundFX();
