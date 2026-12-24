// Bubble Hop — Stick Figure Word-Typing Arcade Game
// Player stands on top of a floating soap bubble and must type the word inside
// before the bubble inflates and pops! Works on Phone, iPad, Laptop & TV.
(function () {
  const BEST_KEY = "bubble_hop_best_v1";

  const DEFAULT_WORDS = [
    "JUMP", "STAR", "CLOUD", "WAVE", "MINT", "GLOW", "DASH", "WIND",
    "FROG", "CAKE", "LEAF", "SPARK", "ZOOM", "PLAY", "BLUE", "RING",
    "MOON", "FAST", "SNOW", "BIRD", "GOLD", "PEAR", "KITE", "SHIP",
    "BANANA", "ROCKET", "COMET", "PILLOW", "JUNGLE", "PLANET", "BUBBLE",
    "WIZARD", "LANTERN", "SILVER", "COFFEE", "DRAGON", "PICKLE", "PUZZLE",
    "TURTLE", "PIRATE", "GUITAR", "CASTLE", "SPRING", "MAGNET", "BOTTLE",
    "LIGHTNING", "TELESCOPE", "AVALANCHE", "BUTTERFLY", "ADVENTURE",
    "CHOCOLATE", "TRAMPOLINE", "CHAMELEON", "FIREWORKS", "SUNFLOWER",
    "WATERFALL", "PINEAPPLE", "ASTRONAUT", "LABYRINTH", "CAROUSEL",
  ];

  function playPop(pitch = 1) {
    if (window.soundFX && !window.soundFX.muted) {
      window.soundFX.playTone(360 * pitch, 0.08, "sine", 0.14, 0);
      window.soundFX.playTone(620 * pitch, 0.12, "triangle", 0.12, 0.03);
    }
  }

  function playTypeOk(idx) {
    if (window.soundFX && !window.soundFX.muted) {
      const freq = 420 + Math.min(idx, 10) * 35;
      window.soundFX.playTone(freq, 0.05, "sine", 0.06, 0);
    }
  }

  function playMiss() {
    if (window.soundFX && !window.soundFX.muted) {
      window.soundFX.playTone(170, 0.18, "sawtooth", 0.09, 0);
    }
  }

  function playBurstLose() {
    if (window.soundFX && !window.soundFX.muted) {
      window.soundFX.playTone(220, 0.15, "sawtooth", 0.12, 0);
      window.soundFX.playTone(130, 0.28, "triangle", 0.14, 0.1);
    }
  }

  class BubbleHopGame {
    constructor(canvas, hudCallbacks, wordList = null, options = null) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.hud = hudCallbacks || {};
      this.options = options || {};
      this.colorMode = this.options.bubbleColorMode || "classic";
      this.words = Array.isArray(wordList) && wordList.length ? wordList.map((w) => String(w).toUpperCase()) : DEFAULT_WORDS;

      this.rafId = null;
      this.lastTime = 0;
      this.running = false;
      this.gameOver = false;

      this.score = 0;
      this.best = Number(localStorage.getItem(BEST_KEY) || "0");
      this.lives = 3;
      this.streak = 0;
      this.maxStreak = 0;
      this.popped = 0;
      this.wordLimit = 25;
      this.won = false;
      this.level = 1;

      this.typed = "";
      this.shakeTimer = 0;
      this.flashText = "";
      this.flashTimer = 0;
      this.flashColor = "#059669";

      this.particles = [];
      this.ambient = [];
      this.bubble = null;
      this.nextBubble = null;
      this.stick = {
        x: 0,
        y: 0,
        vx: 0,
        vy: 0,
        state: "stand", // 'stand' | 'hop' | 'fall'
        hopProgress: 0,
        fromX: 0,
        fromY: 0,
        cheerTimer: 0,
        fallAngle: 0,
      };

      this._resize = this._resize.bind(this);
      this._loop = this._loop.bind(this);
      this._resize();
      window.addEventListener("resize", this._resize);
      this._seedAmbient();
      this._drawFrame(0);
    }

    _resize() {
      const parent = this.canvas.parentElement;
      const w = parent ? parent.clientWidth : window.innerWidth;
      const h = Math.max(320, Math.min(500, window.innerHeight * 0.56));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.width = w;
      this.height = h;
      this.canvas.width = Math.floor(w * dpr);
      this.canvas.height = Math.floor(h * dpr);
      this.canvas.style.width = `${w}px`;
      this.canvas.style.height = `${h}px`;
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    _seedAmbient() {
      this.ambient = Array.from({ length: 16 }, () => ({
        x: Math.random() * this.width,
        y: Math.random() * this.height,
        r: 4 + Math.random() * 14,
        speed: 12 + Math.random() * 24,
        drift: Math.random() * Math.PI * 2,
      }));
    }

    _pickWord() {
      const easy = this.words.filter((w) => w.length <= 5);
      const med = this.words.filter((w) => w.length >= 5 && w.length <= 7);
      const hard = this.words.filter((w) => w.length >= 7);
      let pool = this.words;
      if (this.level <= 2 && easy.length) pool = easy;
      else if (this.level <= 4 && med.length) pool = med;
      else if (hard.length && Math.random() < 0.65) pool = hard;
      const prev = this.bubble ? this.bubble.word : "";
      let candidate = pool[Math.floor(Math.random() * pool.length)];
      for (let i = 0; i < 6 && candidate === prev; i++) {
        candidate = pool[Math.floor(Math.random() * pool.length)];
      }
      return candidate;
    }

    _makeBubble(slot = "active") {
      const word = this._pickWord();
      const baseRadius = Math.max(66, Math.min(115, 42 + word.length * 9.5));
      const baseTime = Math.max(3.6, 8.5 - (this.level - 1) * 0.55) + word.length * 0.28;
      const cx = this.width * (0.28 + Math.random() * 0.44);
      const cy = slot === "active" ? this.height * 0.58 : this.height * 0.64;
      return {
        word,
        x: cx,
        y: cy,
        anchorX: cx,
        anchorY: cy,
        r: baseRadius,
        age: 0,
        maxAge: baseTime,
        phase: Math.random() * Math.PI * 2,
        hue: 185 + Math.random() * 65,
      };
    }

    start() {
      this.score = 0;
      this.lives = 3;
      this.streak = 0;
      this.maxStreak = 0;
      this.popped = 0;
      this.wordLimit = 25;
      this.won = false;
      this.level = 1;
      this.typed = "";
      this.particles = [];
      this.gameOver = false;
      this.running = true;

      this.bubble = this._makeBubble("active");
      this.nextBubble = this._makeBubble("next");
      this.stick.state = "stand";
      this.stick.x = this.bubble.x;
      this.stick.y = this.bubble.y - this.bubble.r;
      this.stick.cheerTimer = 0.4;
      this.stick.fallAngle = 0;

      this._emitHud();
      this.lastTime = performance.now();
      if (this.rafId) cancelAnimationFrame(this.rafId);
      this.rafId = requestAnimationFrame(this._loop);
    }

    startWithWord(word, durationSec) {
      this.start();
      if (word) this.setTargetWord(word, durationSec);
    }

    setTargetWord(word, durationSec) {
      const w = String(word || "BUBBLE").toUpperCase();
      const baseRadius = Math.max(66, Math.min(115, 42 + w.length * 9.5));
      const cx = this.width * (0.28 + Math.random() * 0.44);
      const cy = this.height * 0.58;
      this.bubble = {
        word: w,
        x: cx,
        y: cy,
        anchorX: cx,
        anchorY: cy,
        r: baseRadius,
        age: 0,
        maxAge: Number(durationSec) > 0 ? Number(durationSec) : 8,
        phase: Math.random() * Math.PI * 2,
        hue: 185 + Math.random() * 65,
      };
      this.typed = "";
      if (this.stick.state === "stand") {
        this.stick.x = cx;
        this.stick.y = cy - baseRadius;
      }
      this._emitHud();
    }

    destroy() {
      this.running = false;
      if (this.rafId) cancelAnimationFrame(this.rafId);
      window.removeEventListener("resize", this._resize);
    }

    _emitHud() {
      if (this.hud.onUpdate) {
        this.hud.onUpdate({
          score: this.score,
          best: this.best,
          lives: this.lives,
          streak: this.streak,
          maxStreak: this.maxStreak,
          popped: this.popped,
          wordLimit: this.wordLimit,
          won: this.won,
          level: this.level,
          typed: this.typed,
          word: this.bubble ? this.bubble.word : "",
          gameOver: this.gameOver,
        });
      }
    }

    handleChar(ch) {
      if (!this.running || this.gameOver || !this.bubble) return;
      const letter = String(ch || "").toUpperCase();
      if (!/^[A-Z]$/.test(letter)) return;

      const target = this.bubble.word;
      const expected = target[this.typed.length];
      if (letter === expected) {
        this.typed += letter;
        playTypeOk(this.typed.length);
        this.stick.cheerTimer = 0.25;
        if (this.typed === target) {
          this._onWordComplete();
        }
      } else {
        this.shakeTimer = 0.22;
        playMiss();
      }
      this._emitHud();
    }

    handleBackspace() {
      if (!this.running || this.gameOver) return;
      if (this.typed.length > 0) {
        this.typed = this.typed.slice(0, -1);
        this._emitHud();
      }
    }

    _spawnPop(x, y, r, color) {
      for (let i = 0; i < 24; i++) {
        const ang = (Math.PI * 2 * i) / 24 + Math.random() * 0.2;
        const spd = 80 + Math.random() * 190;
        this.particles.push({
          x: x + Math.cos(ang) * r * 0.5,
          y: y + Math.sin(ang) * r * 0.5,
          vx: Math.cos(ang) * spd,
          vy: Math.sin(ang) * spd - 40,
          r: 3 + Math.random() * 5,
          alpha: 1,
          color: i % 3 === 0 ? "#ffffff" : color,
        });
      }
    }

    _onWordComplete() {
      const b = this.bubble;
      const remainPct = Math.max(0, 1 - b.age / b.maxAge);
      this.streak += 1;
      this.maxStreak = Math.max(this.maxStreak, this.streak);
      this.popped += 1;
      const bonus = Math.round(remainPct * 5);
      const mult = this.streak >= 5 ? 2 : 1;
      const earned = (10 + bonus) * mult;
      this.score += earned;
      if (this.score > this.best) {
        this.best = this.score;
        try { localStorage.setItem(BEST_KEY, String(this.best)); } catch {}
      }
      this.level = 1 + Math.floor(this.popped / 5);

      this._spawnPop(b.x, b.y, b.r, `hsl(${b.hue}, 85%, 70%)`);
      playPop(1 + Math.min(this.streak, 8) * 0.06);
      this.flashText = mult > 1 ? `+${earned}  ×2 STREAK!` : `+${earned}`;
      this.flashColor = mult > 1 ? "#d97706" : "#059669";
      this.flashTimer = 0.9;

      // Hop stick figure to the next bubble!
      this.stick.fromX = this.stick.x;
      this.stick.fromY = this.stick.y;
      this.stick.state = "hop";
      this.stick.hopProgress = 0;

      if (this.hud.onPop) {
        this.hud.onPop({ word: b.word, bonus, score: this.score, streak: this.streak });
      } else if (this.popped >= this.wordLimit) {
        this.running = false;
        this.gameOver = true;
        this.won = true;
        this.flashText = `YOU WIN! ${this.wordLimit}/${this.wordLimit}!`;
        this.flashColor = "#d97706";
        this.flashTimer = 1.6;
        this.typed = "";
        this._emitHud();
        return;
      } else {
        this.bubble = this.nextBubble || this._makeBubble("active");
        this.bubble.age = 0;
        this.nextBubble = this._makeBubble("next");
      }
      this.typed = "";
    }

    _onBubbleBurst() {
      const b = this.bubble;
      this._spawnPop(b.x, b.y, b.r, "#e11d48");
      playBurstLose();
      this.lives -= 1;
      this.streak = 0;
      this.typed = "";
      this.shakeTimer = 0.35;
      this.flashText = "POP! -1 ♥";
      this.flashColor = "#e11d48";
      this.flashTimer = 1.0;

      if (this.hud.onBurst) {
        this.hud.onBurst({ word: b.word, lives: this.lives });
      }

      if (this.lives <= 0) {
        this.running = false;
        this.gameOver = true;
        this.stick.state = "fall";
        this.stick.vy = -140;
        this.stick.vx = (Math.random() - 0.5) * 80;
        this._emitHud();
        return;
      }

      if (!this.hud.onBurst) {
        this.bubble = this._makeBubble("active");
      }
      this.stick.fromX = b.x;
      this.stick.fromY = b.y - b.r;
      this.stick.state = "hop";
      this.stick.hopProgress = 0;
      this._emitHud();
    }

    _loop(now) {
      const dt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
      this.lastTime = now;
      this._update(dt);
      this._drawFrame(now / 1000);
      if (this.running || this.particles.length > 0 || this.stick.state === "fall") {
        this.rafId = requestAnimationFrame(this._loop);
      }
    }

    _update(dt) {
      // Ambient background bubbles
      for (const a of this.ambient) {
        a.y -= a.speed * dt;
        a.drift += dt * 1.4;
        a.x += Math.sin(a.drift) * 14 * dt;
        if (a.y < -a.r * 2) {
          a.y = this.height + a.r * 2;
          a.x = Math.random() * this.width;
        }
      }

      // Particles
      for (const p of this.particles) {
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vy += 260 * dt;
        p.alpha -= dt * 1.65;
      }
      this.particles = this.particles.filter((p) => p.alpha > 0);

      if (this.shakeTimer > 0) this.shakeTimer = Math.max(0, this.shakeTimer - dt);
      if (this.flashTimer > 0) this.flashTimer = Math.max(0, this.flashTimer - dt);
      if (this.stick.cheerTimer > 0) this.stick.cheerTimer = Math.max(0, this.stick.cheerTimer - dt);

      if (this.running && this.bubble) {
        const b = this.bubble;
        b.age += dt;
        b.phase += dt * 2.1;
        b.x = b.anchorX + Math.sin(b.phase) * 18;
        b.y = b.anchorY + Math.cos(b.phase * 1.3) * 10;

        if (b.age >= b.maxAge) {
          this._onBubbleBurst();
          return;
        }

        const topY = b.y - b.r * (1 + (b.age / b.maxAge) * 0.16);
        if (this.stick.state === "hop") {
          this.stick.hopProgress = Math.min(1, this.stick.hopProgress + dt * 4.2);
          const t = this.stick.hopProgress;
          this.stick.x = this.stick.fromX + (b.x - this.stick.fromX) * t;
          const arc = Math.sin(t * Math.PI) * 85;
          this.stick.y = this.stick.fromY + (topY - this.stick.fromY) * t - arc;
          if (t >= 1) this.stick.state = "stand";
        } else {
          this.stick.x = b.x;
          this.stick.y = topY;
        }
      } else if (this.stick.state === "fall") {
        this.stick.vy += 520 * dt;
        this.stick.x += this.stick.vx * dt;
        this.stick.y += this.stick.vy * dt;
        this.stick.fallAngle += dt * 5;
      }
    }

    _drawStickFigure(x, y, t, urgency) {
      const ctx = this.ctx;
      ctx.save();
      ctx.translate(x, y);
      if (this.stick.state === "fall") {
        ctx.rotate(this.stick.fallAngle);
      } else {
        const wobble = Math.sin(t * (4 + urgency * 10)) * (0.04 + urgency * 0.14);
        ctx.rotate(wobble);
      }

      const armLift = this.stick.cheerTimer > 0 ? -18 : urgency > 0.65 ? -10 + Math.sin(t * 16) * 8 : Math.sin(t * 4) * 5;
      ctx.strokeStyle = "#111827";
      ctx.lineWidth = 4.2;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";

      // Legs standing on top of bubble
      ctx.beginPath();
      ctx.moveTo(0, -24);
      ctx.lineTo(-10, -2);
      ctx.moveTo(0, -24);
      ctx.lineTo(10, -2);
      ctx.stroke();

      // Torso
      ctx.beginPath();
      ctx.moveTo(0, -24);
      ctx.lineTo(0, -48);
      ctx.stroke();

      // Arms
      ctx.beginPath();
      ctx.moveTo(0, -43);
      ctx.lineTo(-16, -34 + armLift);
      ctx.moveTo(0, -43);
      ctx.lineTo(16, -34 + armLift);
      ctx.stroke();

      // Head
      ctx.fillStyle = "#111827";
      ctx.beginPath();
      ctx.arc(0, -60, 12, 0, Math.PI * 2);
      ctx.fill();

      // Cute eyes
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(-4, -61, 1.9, 0, Math.PI * 2);
      ctx.arc(4, -61, 1.9, 0, Math.PI * 2);
      ctx.fill();

      // Mouth (smile normally, 'O' when panicking!)
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      if (urgency > 0.72 || this.stick.state === "fall") {
        ctx.arc(0, -55, 3, 0, Math.PI * 2);
      } else {
        ctx.arc(0, -57, 4, 0.15 * Math.PI, 0.85 * Math.PI);
      }
      ctx.stroke();

      ctx.restore();
    }

    _drawBubble(b, isNext, t) {
      const ctx = this.ctx;
      const pct = isNext ? 0 : Math.min(1, b.age / b.maxAge);
      const pulse = pct > 0.72 ? Math.sin(t * 28) * 3.5 : 0;
      const r = b.r * (1 + pct * 0.16) + pulse;
      let hue = b.hue;
      if (this.colorMode === "rainbow") {
        hue = (b.hue + t * 75) % 360;
      } else if (this.colorMode === "neon") {
        hue = (280 + Math.sin(t * 2.4 + b.phase) * 90 + 360) % 360;
      } else if (this.colorMode === "sunset") {
        hue = (10 + Math.sin(t * 1.8 + b.phase) * 35 + 360) % 360;
      } else if (this.colorMode === "pastel") {
        hue = (b.hue + t * 35) % 360;
      }
      if (pct > 0.7) hue = 6;
      else if (pct > 0.45 && this.colorMode === "classic") hue = 38;

      ctx.save();
      ctx.translate(b.x, b.y);
      if (isNext) ctx.globalAlpha = 0.25;

      // Soft radial soap-bubble body
      const grad = ctx.createRadialGradient(-r * 0.3, -r * 0.3, r * 0.1, 0, 0, r);
      grad.addColorStop(0, `hsla(${hue}, 100%, 92%, 0.42)`);
      grad.addColorStop(0.7, `hsla(${hue}, 82%, 62%, 0.22)`);
      grad.addColorStop(1, `hsla(${hue}, 90%, 56%, 0.56)`);

      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.fill();

      // Countdown ring
      if (!isNext) {
        ctx.strokeStyle = pct > 0.7 ? "#e11d48" : pct > 0.45 ? "#d97706" : "#0d9488";
        ctx.lineWidth = 5;
        ctx.beginPath();
        ctx.arc(0, 0, r + 4, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * (1 - pct));
        ctx.stroke();
      }

      // Glossy highlight
      ctx.fillStyle = "rgba(255,255,255,0.45)";
      ctx.beginPath();
      ctx.ellipse(-r * 0.35, -r * 0.36, r * 0.22, r * 0.11, -Math.PI / 5, 0, Math.PI * 2);
      ctx.fill();

      // Word inside bubble with live typed coloring
      const fontSize = Math.max(18, Math.min(34, (r * 1.45) / Math.max(4, b.word.length * 0.62)));
      ctx.font = `900 ${fontSize}px ui-rounded, "SF Pro Rounded", system-ui, sans-serif`;
      ctx.textBaseline = "middle";
      ctx.textAlign = "left";

      const totalW = ctx.measureText(b.word).width;
      let cursorX = -totalW / 2;
      for (let i = 0; i < b.word.length; i++) {
        const ch = b.word[i];
        const done = !isNext && i < this.typed.length;
        ctx.fillStyle = done ? "#059669" : "#111827";
        ctx.shadowColor = "rgba(255, 255, 255, 0.85)";
        ctx.shadowBlur = 4;
        ctx.fillText(ch, cursorX, 2);
        cursorX += ctx.measureText(ch).width;
      }

      ctx.restore();
    }

    _drawFrame(t) {
      const ctx = this.ctx;
      ctx.save();
      if (this.shakeTimer > 0) {
        const amp = this.shakeTimer * 18;
        ctx.translate((Math.random() - 0.5) * amp, (Math.random() - 0.5) * amp);
      }

      // Modern airy sky-mint gradient
      const bg = ctx.createLinearGradient(0, 0, 0, this.height);
      bg.addColorStop(0, "#eef2ff");
      bg.addColorStop(1, "#f0fdfa");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, this.width, this.height);

      // Ambient bubbles
      for (const a of this.ambient) {
        ctx.strokeStyle = "rgba(79, 70, 229, 0.14)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(a.x, a.y, a.r, 0, Math.PI * 2);
        ctx.stroke();
      }

      // Active & subtle preview bubble
      if (this.nextBubble && !this.gameOver) {
        this._drawBubble(this.nextBubble, true, t);
      }
      if (this.bubble && !this.gameOver) {
        this._drawBubble(this.bubble, false, t);
        const urgency = Math.min(1, this.bubble.age / this.bubble.maxAge);
        this._drawStickFigure(this.stick.x, this.stick.y, t, urgency);
      } else if (this.stick.state === "fall") {
        this._drawStickFigure(this.stick.x, this.stick.y, t, 1);
      }

      // Pop particles
      for (const p of this.particles) {
        ctx.globalAlpha = Math.max(0, p.alpha);
        ctx.fillStyle = p.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      // Floating score flash
      if (this.flashTimer > 0 && this.flashText) {
        ctx.font = `900 28px ui-rounded, system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.fillStyle = this.flashColor;
        ctx.globalAlpha = Math.min(1, this.flashTimer * 1.4);
        ctx.fillText(this.flashText, this.width / 2, 54 - (1 - this.flashTimer) * 20);
        ctx.globalAlpha = 1;
      }

      ctx.restore();
    }
  }

  window.BubbleHopGame = BubbleHopGame;
})();
