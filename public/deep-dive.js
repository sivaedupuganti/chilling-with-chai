// Space Launch Multiplayer Reveal Canvas — Rarest answers fly farthest from Earth! (zero dependencies)

(function () {
  const TIER_COLORS = {
    krillion: { fill: "#F59E0B", glow: "#FDE047", text: "#FEF08A", badgeBg: "rgba(245, 158, 11, 0.28)", border: "#FBBF24" },
    deep_cut: { fill: "#A855F7", glow: "#D8B4FE", text: "#E9D5FF", badgeBg: "rgba(168, 85, 247, 0.28)", border: "#C084FC" },
    rare: { fill: "#06B6D4", glow: "#67E8F9", text: "#CFFAFE", badgeBg: "rgba(6, 182, 212, 0.28)", border: "#22D3EE" },
    schooler: { fill: "#3B82F6", glow: "#93C5FD", text: "#DBEAFE", badgeBg: "rgba(59, 130, 246, 0.28)", border: "#60A5FA" },
    too_clever: { fill: "#F97316", glow: "#FDBA74", text: "#FFEDD5", badgeBg: "rgba(249, 115, 22, 0.28)", border: "#FB923C" },
    plankton: { fill: "#10B981", glow: "#6EE7B7", text: "#D1FAE5", badgeBg: "rgba(16, 185, 129, 0.26)", border: "#34D399" },
    invalid: { fill: "#94A3B8", glow: "#CBD5E1", text: "#E2E8F0", badgeBg: "rgba(148, 163, 184, 0.24)", border: "#94A3B8" },
  };

  // Altitude increases UPWARD away from Earth (0 km = Earth Launchpad, 1000 km = Deep Space)
  const ALTITUDE_ZONES = [
    { alt: 0, label: "LAUNCHPAD", tier: "Scrubbed · 0 pts", color: "rgba(241,245,249,0.75)" },
    { alt: 100, label: "TROPOSPHERE", tier: "Liftoff · 10 pts", color: "rgba(167,243,208,0.8)" },
    { alt: 150, label: "STRATOSPHERE", tier: "Trap · 15 pts", color: "rgba(253,186,116,0.72)" },
    { alt: 300, label: "LOW ORBIT", tier: "Low Orbit · 30 pts", color: "rgba(147,197,253,0.78)" },
    { alt: 600, label: "LUNAR SPACE", tier: "Lunar Orbit · 60 pts", color: "rgba(103,232,249,0.82)" },
    { alt: 850, label: "OUTER PLANETS", tier: "Interplanetary · 85 pts", color: "rgba(216,180,254,0.85)" },
    { alt: 1000, label: "DEEP SPACE", tier: "One in a Galaxy! · 100 pts", color: "rgba(253,224,71,0.96)" },
  ];

  function easeOutCubic(t) {
    return 1 - Math.pow(1 - t, 3);
  }

  function easeInOutQuad(t) {
    return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }

  function truncate(str, maxChars) {
    const s = String(str || "");
    return s.length > maxChars ? s.slice(0, maxChars - 1) + "…" : s;
  }

  class DeepDiveOcean {
    constructor(canvas, results, options = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.options = options;
      this.rafId = null;
      this.destroyed = false;
      this.width = 800;
      this.height = 580;
      this.time = 0;
      this.lastTs = 0;

      // Twinkling starfield in upper 70% (above atmosphere)
      this.stars = Array.from({ length: 85 }, () => ({
        x: Math.random(),
        y: Math.random() * 0.72,
        r: 0.7 + Math.random() * 1.9,
        phase: Math.random() * Math.PI * 2,
        speed: 1.5 + Math.random() * 2.5,
        color: Math.random() > 0.75 ? "#BAE6FD" : Math.random() > 0.85 ? "#FDE68A" : "#FFFFFF",
      }));

      // Drifting cumulus clouds near Earth's Troposphere
      this.clouds = Array.from({ length: 6 }, (_, i) => ({
        x: (i / 6) + Math.random() * 0.12,
        y: 0.81 + (i % 2) * 0.045,
        w: 44 + Math.random() * 34,
        speed: 0.006 + Math.random() * 0.008,
      }));

      // Orbiting satellite in Low Earth Orbit
      this.satellite = { x: 0.2, speed: 0.028 };

      // Occasional shooting star in deep space
      this.shootingStar = { active: false, x: 0, y: 0, vx: 0, vy: 0, life: 0, cooldown: 2.0 };

      this.exhaustParticles = [];
      this.burstParticles = [];
      this.rockets = [];

      this._onResize = () => this.resize();
      window.addEventListener("resize", this._onResize);
      this.resize();
      this.setResults(results || [], { fromSurface: true });
      this._startLoop();
    }

    resize() {
      if (!this.canvas) return;
      const rect = this.canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(320, Math.round(rect.width || 720));
      const h = Math.max(480, Math.round(rect.height || 580));
      this.width = w;
      this.height = h;
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    // 0 km = bottom launchpad near Earth; 1000 km = top Deep Space (farthest from Earth!)
    _altToY(alt) {
      const topPad = 62;
      const bottomPad = 68;
      const usable = this.height - topPad - bottomPad;
      const frac = clamp(alt / 1000, 0, 1);
      return (this.height - bottomPad) - frac * usable;
    }

    setResults(results, { fromSurface = false } = {}) {
      const list = Array.isArray(results) ? results : [];
      const prevById = Object.fromEntries(this.rockets.map((r) => [r.playerId, r]));
      const maxAlt = Math.max(0, ...list.map((r) => Number(r.depth || 0)));

      const count = Math.max(1, list.length);
      this.rockets = list.map((r, idx) => {
        const prev = prevById[r.playerId];
        const isValidating = Boolean(r.validating);
        const targetAlt = isValidating ? 0 : Number(r.depth || 0);
        const startAlt = fromSurface ? 0 : prev ? prev.currentAlt : 0;
        const delta = Math.abs(targetAlt - startAlt);
        const justVerifiedLiftoff = !fromSurface && prev && prev.validating && !isValidating && targetAlt > 0;
        // Suspenseful liftoff: higher altitude rockets roar upward longer past lower rockets!
        const duration =
          fromSurface || justVerifiedLiftoff
            ? 0.85 + (targetAlt / 1000) * 2.25 + (idx % 3) * 0.08
            : Math.max(0.45, Math.min(1.4, (delta / 1000) * 1.3 + 0.45));

        const laneFrac = count === 1 ? 0.5 : (idx + 0.5) / count;
        if (justVerifiedLiftoff && window.soundFX && typeof window.soundFX.divePlunge === "function") {
          window.soundFX.divePlunge(targetAlt);
        }
        return {
          ...r,
          validating: isValidating,
          laneFrac,
          startAlt,
          targetAlt,
          currentAlt: startAlt,
          elapsed: 0,
          duration,
          landed: isValidating ? true : delta === 0 && !fromSurface,
          ripple: 0,
          bobPhase: idx * 1.6 + Math.random() * 2,
          isFarthest: !isValidating && maxAlt > 0 && targetAlt === maxAlt,
          labelRow: idx % 2,
        };
      });

      if (fromSurface) {
        this.exhaustParticles = [];
        this.burstParticles = [];
        if (window.soundFX && typeof window.soundFX.divePlunge === "function") {
          window.soundFX.divePlunge(maxAlt);
        }
      }
    }

    replay() {
      const raw = this.rockets.map((r) => ({
        playerId: r.playerId,
        playerName: r.playerName,
        playerColor: r.playerColor,
        rawAnswer: r.rawAnswer,
        canonical: r.canonical,
        matched: r.matched,
        spellCorrected: r.spellCorrected,
        tier: r.tier,
        tierLabel: r.tierLabel,
        points: r.points,
        depth: r.targetAlt,
        zone: r.zone,
        sharedCount: r.sharedCount,
        overridden: r.overridden,
      }));
      this.setResults(raw, { fromSurface: true });
    }

    destroy() {
      this.destroyed = true;
      if (this.rafId) cancelAnimationFrame(this.rafId);
      window.removeEventListener("resize", this._onResize);
    }

    _spawnSupernova(x, y, tier) {
      const style = TIER_COLORS[tier] || TIER_COLORS.schooler;
      const count = tier === "krillion" ? 42 : tier === "deep_cut" ? 26 : 14;
      for (let i = 0; i < count; i++) {
        const angle = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.35;
        const speed = 38 + Math.random() * (tier === "krillion" ? 125 : 75);
        this.burstParticles.push({
          x,
          y,
          vx: Math.cos(angle) * speed,
          vy: Math.sin(angle) * speed,
          r: 1.8 + Math.random() * (tier === "krillion" ? 3.8 : 2.4),
          alpha: 1,
          decay: 0.72 + Math.random() * 0.55,
          color: i % 3 === 0 ? "#FFFFFF" : style.glow,
        });
      }
    }

    _startLoop() {
      const step = (ts) => {
        if (this.destroyed) return;
        const dt = this.lastTs ? Math.min(0.05, (ts - this.lastTs) / 1000) : 0.016;
        this.lastTs = ts;
        this.time += dt;
        this._update(dt);
        this._draw();
        this.rafId = requestAnimationFrame(step);
      };
      this.rafId = requestAnimationFrame(step);
    }

    _update(dt) {
      const compact = this.width < 520;
      const leftMargin = compact ? 54 : 84;
      const rightMargin = compact ? 54 : 132;
      const laneSpan = Math.max(120, this.width - leftMargin - rightMargin);

      // Drift clouds
      for (const c of this.clouds) {
        c.x += c.speed * dt;
        if (c.x > 1.15) c.x = -0.15;
      }

      // Orbit satellite
      this.satellite.x += this.satellite.speed * dt;
      if (this.satellite.x > 1.12) this.satellite.x = -0.12;

      // Occasional shooting star
      const ss = this.shootingStar;
      if (ss.active) {
        ss.x += ss.vx * dt;
        ss.y += ss.vy * dt;
        ss.life -= dt;
        if (ss.life <= 0) {
          ss.active = false;
          ss.cooldown = 3.5 + Math.random() * 4.5;
        }
      } else {
        ss.cooldown -= dt;
        if (ss.cooldown <= 0) {
          ss.active = true;
          ss.x = this.width * (0.2 + Math.random() * 0.6);
          ss.y = this.height * (0.06 + Math.random() * 0.25);
          ss.vx = (Math.random() > 0.5 ? 1 : -1) * (220 + Math.random() * 140);
          ss.vy = 60 + Math.random() * 70;
          ss.life = 0.55;
        }
      }

      // Update rockets
      for (const r of this.rockets) {
        const rx = leftMargin + r.laneFrac * laneSpan;
        if (!r.landed) {
          r.elapsed += dt;
          const t = clamp(r.elapsed / r.duration, 0, 1);
          const eased = r.targetAlt >= r.startAlt ? easeOutCubic(t) : easeInOutQuad(t);
          r.currentAlt = r.startAlt + (r.targetAlt - r.startAlt) * eased;

          // Exhaust plume particles while launching!
          const ry = this._altToY(r.currentAlt);
          if (r.targetAlt > 0 && Math.random() < 0.72) {
            const isHigh = r.currentAlt > 450;
            this.exhaustParticles.push({
              x: rx + (Math.random() - 0.5) * 8,
              y: ry + 16,
              vx: (Math.random() - 0.5) * 16,
              vy: 28 + Math.random() * 38,
              r: isHigh ? 2 + Math.random() * 2.5 : 3 + Math.random() * 4,
              alpha: 0.85,
              color: isHigh
                ? (TIER_COLORS[r.tier]?.glow || "#67E8F9")
                : Math.random() > 0.45
                ? "#FDBA74"
                : "#E2E8F0",
            });
          }

          if (t >= 1) {
            r.currentAlt = r.targetAlt;
            r.landed = true;
            r.ripple = 1;
            const finalY = this._altToY(r.currentAlt);
            if (r.tier === "krillion" || r.tier === "deep_cut" || r.tier === "rare") {
              this._spawnSupernova(rx, finalY, r.tier);
            }
            if (r.tier === "krillion" && window.soundFX && typeof window.soundFX.krillionGem === "function") {
              window.soundFX.krillionGem();
            }
          }
        } else {
          if (r.ripple > 0) r.ripple = Math.max(0, r.ripple - dt * 1.15);
          // Scrubbed rockets (not currently validating) emit occasional little smoke puffs on the pad
          if (r.tier === "invalid" && !r.validating && Math.random() < 0.08) {
            const ry = this._altToY(0);
            this.exhaustParticles.push({
              x: rx + (Math.random() - 0.5) * 10,
              y: ry + 10,
              vx: (Math.random() - 0.5) * 14,
              vy: -(12 + Math.random() * 14),
              r: 3 + Math.random() * 3,
              alpha: 0.45,
              color: "#CBD5E1",
            });
          }
        }
      }

      // Update exhaust / smoke particles
      for (let i = this.exhaustParticles.length - 1; i >= 0; i--) {
        const p = this.exhaustParticles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.r += dt * 4.5;
        p.alpha -= dt * 1.1;
        if (p.alpha <= 0) this.exhaustParticles.splice(i, 1);
      }

      // Update supernova burst particles
      for (let i = this.burstParticles.length - 1; i >= 0; i--) {
        const p = this.burstParticles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vx *= 0.96;
        p.vy *= 0.96;
        p.alpha -= p.decay * dt;
        if (p.alpha <= 0) this.burstParticles.splice(i, 1);
      }
    }

    _drawRocket(ctx, x, y, color, tier, isThrusting, timePhase, isScrubbed) {
      const style = TIER_COLORS[tier] || TIER_COLORS.schooler;
      ctx.save();
      ctx.translate(x, y);

      const hover = isScrubbed ? 0 : Math.sin(timePhase) * 2.2;
      const shake = isThrusting ? (Math.random() - 0.5) * 1.6 : 0;
      ctx.translate(shake, hover);

      // Cosmic aura for Lunar / Interplanetary / Galaxy
      if (tier === "krillion" || tier === "deep_cut" || tier === "rare") {
        const auraR = tier === "krillion" ? 34 : tier === "deep_cut" ? 26 : 20;
        const grad = ctx.createRadialGradient(0, 0, 3, 0, 0, auraR);
        grad.addColorStop(0, style.glow + "88");
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(0, 0, auraR, 0, Math.PI * 2);
        ctx.fill();
      }

      // Roaring exhaust flame while ascending (or gentle ion thruster glow while orbiting!)
      if (!isScrubbed) {
        const flameH = isThrusting ? 16 + Math.sin(timePhase * 9) * 5 : 7 + Math.sin(timePhase * 5) * 2;
        const flameW = isThrusting ? 6.5 : 3.8;
        ctx.fillStyle = tier === "krillion" ? "#FDE047" : "#F97316";
        ctx.beginPath();
        ctx.moveTo(-flameW, 13);
        ctx.quadraticCurveTo(0, 13 + flameH * 1.25, flameW, 13);
        ctx.closePath();
        ctx.fill();

        ctx.fillStyle = "#FEF9C3";
        ctx.beginPath();
        ctx.moveTo(-flameW * 0.5, 13);
        ctx.quadraticCurveTo(0, 13 + flameH * 0.72, flameW * 0.5, 13);
        ctx.closePath();
        ctx.fill();
      }

      // Left & right stabilizing fins
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(-7, 4);
      ctx.lineTo(-14, 14);
      ctx.lineTo(-6, 12);
      ctx.closePath();
      ctx.fill();

      ctx.beginPath();
      ctx.moveTo(7, 4);
      ctx.lineTo(14, 14);
      ctx.lineTo(6, 12);
      ctx.closePath();
      ctx.fill();

      // Thruster nozzle
      ctx.fillStyle = "#475569";
      ctx.beginPath();
      ctx.moveTo(-5, 11);
      ctx.lineTo(-6.5, 14.5);
      ctx.lineTo(6.5, 14.5);
      ctx.lineTo(5, 11);
      ctx.closePath();
      ctx.fill();

      // Main rocket fuselage (crisp white with player color stripe & nosecone)
      ctx.fillStyle = "#F8FAFC";
      ctx.beginPath();
      ctx.moveTo(0, -19);
      ctx.quadraticCurveTo(9, -8, 8, 11);
      ctx.lineTo(-8, 11);
      ctx.quadraticCurveTo(-9, -8, 0, -19);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(15, 23, 42, 0.35)";
      ctx.lineWidth = 1.1;
      ctx.stroke();

      // Player-colored nosecone cap
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(0, -19);
      ctx.quadraticCurveTo(9, -8, 8, 11);
      ctx.lineTo(-8, 11);
      ctx.quadraticCurveTo(-9, -8, 0, -19);
      ctx.closePath();
      ctx.clip();
      ctx.fillStyle = color;
      ctx.fillRect(-10, -20, 20, 11);
      // Lower accent band
      ctx.fillRect(-10, 7, 20, 4.5);
      ctx.restore();

      // Glowing porthole window
      ctx.fillStyle = "#0F172A";
      ctx.beginPath();
      ctx.arc(0, -1, 4.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#38BDF8";
      ctx.beginPath();
      ctx.arc(0, -1, 2.9, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,0.85)";
      ctx.beginPath();
      ctx.arc(-1, -2, 1, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
    }

    _draw() {
      const ctx = this.ctx;
      const w = this.width;
      const h = this.height;
      const padY = this._altToY(0);
      const deepSpaceY = this._altToY(1000);

      // 1. Vertical Space-to-Earth sky gradient (Deep Space at TOP -> Bright Earth Sky at BOTTOM)
      const skyGrad = ctx.createLinearGradient(0, 0, 0, h);
      skyGrad.addColorStop(0.0, "#050314");   // Deep Space / Nebula
      skyGrad.addColorStop(0.18, "#0B0A24");  // Outer Planets
      skyGrad.addColorStop(0.38, "#0F172A");  // Lunar Space
      skyGrad.addColorStop(0.60, "#1E296B");  // Low Earth Orbit
      skyGrad.addColorStop(0.76, "#1D4ED8");  // Stratosphere
      skyGrad.addColorStop(0.88, "#0284C7");  // Troposphere
      skyGrad.addColorStop(0.96, "#38BDF8");  // Horizon glow
      skyGrad.addColorStop(1.0, "#0EA5E9");
      ctx.fillStyle = skyGrad;
      ctx.fillRect(0, 0, w, h);

      // 2. Radiant Deep Space Nebula glow at the very top (1,000 km — farthest from Earth!)
      const neb1 = ctx.createRadialGradient(w * 0.35, deepSpaceY - 8, 12, w * 0.35, deepSpaceY - 8, w * 0.45);
      neb1.addColorStop(0, "rgba(245, 158, 11, 0.28)");
      neb1.addColorStop(0.45, "rgba(168, 85, 247, 0.16)");
      neb1.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = neb1;
      ctx.fillRect(0, 0, w, h * 0.38);

      const neb2 = ctx.createRadialGradient(w * 0.72, deepSpaceY + 20, 8, w * 0.72, deepSpaceY + 20, w * 0.38);
      neb2.addColorStop(0, "rgba(56, 189, 248, 0.20)");
      neb2.addColorStop(0.5, "rgba(139, 92, 246, 0.12)");
      neb2.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = neb2;
      ctx.fillRect(0, 0, w, h * 0.4);

      // 3. Twinkling Starfield
      for (const st of this.stars) {
        const twinkle = 0.28 + 0.72 * (0.5 + 0.5 * Math.sin(this.time * st.speed + st.phase));
        ctx.fillStyle = st.color;
        ctx.globalAlpha = twinkle;
        ctx.beginPath();
        ctx.arc(st.x * w, st.y * h, st.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      // 4. Shooting star streak
      const ss = this.shootingStar;
      if (ss.active) {
        ctx.save();
        const sg = ctx.createLinearGradient(ss.x, ss.y, ss.x - ss.vx * 0.14, ss.y - ss.vy * 0.14);
        sg.addColorStop(0, "rgba(255,255,255,0.95)");
        sg.addColorStop(1, "rgba(255,255,255,0)");
        ctx.strokeStyle = sg;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(ss.x, ss.y);
        ctx.lineTo(ss.x - ss.vx * 0.14, ss.y - ss.vy * 0.14);
        ctx.stroke();
        ctx.restore();
      }

      // 5. Celestial landmarks in background!
      // Ringed Saturn near 850 km (Outer Planets)
      const satX = w * 0.16;
      const satY = this._altToY(850);
      ctx.save();
      ctx.translate(satX, satY);
      ctx.fillStyle = "rgba(216, 180, 254, 0.28)";
      ctx.beginPath();
      ctx.arc(0, 0, 14, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "rgba(253, 224, 71, 0.38)";
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      ctx.ellipse(0, 0, 27, 7, -0.26, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      // Glowing cratered Moon near 600 km (Lunar Space)
      const moonX = w * 0.80;
      const moonY = this._altToY(600);
      ctx.save();
      const moonGlow = ctx.createRadialGradient(moonX, moonY, 6, moonX, moonY, 34);
      moonGlow.addColorStop(0, "rgba(226, 232, 240, 0.30)");
      moonGlow.addColorStop(1, "rgba(226, 232, 240, 0)");
      ctx.fillStyle = moonGlow;
      ctx.beginPath();
      ctx.arc(moonX, moonY, 34, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "rgba(226, 232, 240, 0.34)";
      ctx.beginPath();
      ctx.arc(moonX, moonY, 16, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "rgba(148, 163, 184, 0.35)";
      ctx.beginPath();
      ctx.arc(moonX - 5, moonY - 4, 3.2, 0, Math.PI * 2);
      ctx.arc(moonX + 6, moonY + 3, 2.5, 0, Math.PI * 2);
      ctx.arc(moonX - 1, moonY + 7, 2, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // Orbiting Satellite near 300 km (Low Earth Orbit)
      const leoY = this._altToY(300) - 8;
      const leoX = this.satellite.x * w;
      ctx.save();
      ctx.translate(leoX, leoY);
      ctx.fillStyle = "rgba(147, 197, 253, 0.45)";
      ctx.fillRect(-14, -2.5, 9, 5);
      ctx.fillRect(5, -2.5, 9, 5);
      ctx.fillStyle = "rgba(241, 245, 249, 0.55)";
      ctx.fillRect(-3, -4, 6, 8);
      ctx.restore();

      // 6. Soft clouds in the Troposphere (near 100 km)
      ctx.save();
      ctx.fillStyle = "rgba(255, 255, 255, 0.22)";
      for (const c of this.clouds) {
        const cx = c.x * w;
        const cy = c.y * h;
        ctx.beginPath();
        ctx.arc(cx, cy, c.w * 0.26, 0, Math.PI * 2);
        ctx.arc(cx + c.w * 0.22, cy - 5, c.w * 0.3, 0, Math.PI * 2);
        ctx.arc(cx + c.w * 0.48, cy, c.w * 0.24, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // 7. Curved Earth horizon & launchpad deck at the bottom (0 km)
      ctx.save();
      // Subtle atmospheric rim glow
      const rimGrad = ctx.createLinearGradient(0, padY - 18, 0, h);
      rimGrad.addColorStop(0, "rgba(125, 211, 252, 0)");
      rimGrad.addColorStop(0.5, "rgba(125, 211, 252, 0.28)");
      rimGrad.addColorStop(1, "rgba(15, 23, 42, 0.65)");
      ctx.fillStyle = rimGrad;
      ctx.fillRect(0, padY - 18, w, h - padY + 18);

      // Curved Earth surface
      ctx.beginPath();
      ctx.moveTo(0, h);
      ctx.lineTo(0, padY + 20);
      ctx.quadraticCurveTo(w * 0.5, padY + 4, w, padY + 20);
      ctx.lineTo(w, h);
      ctx.closePath();
      const earthGrad = ctx.createLinearGradient(0, padY + 6, 0, h);
      earthGrad.addColorStop(0, "#0F766E");
      earthGrad.addColorStop(0.4, "#0F172A");
      earthGrad.addColorStop(1, "#020617");
      ctx.fillStyle = earthGrad;
      ctx.fill();
      ctx.strokeStyle = "rgba(125, 211, 252, 0.55)";
      ctx.lineWidth = 1.6;
      ctx.stroke();

      // Launchpad runway bar
      ctx.fillStyle = "rgba(51, 65, 85, 0.9)";
      roundRectPath(ctx, w * 0.08, padY + 13, w * 0.84, 8, 4);
      ctx.fill();
      ctx.restore();

      // 8. Altitude guide lines & labels
      const compact = w < 520;
      ctx.save();
      for (const z of ALTITUDE_ZONES) {
        const zy = this._altToY(z.alt);
        ctx.strokeStyle = z.alt === 1000 ? "rgba(251, 191, 36, 0.45)" : "rgba(255, 255, 255, 0.13)";
        ctx.setLineDash(z.alt === 1000 ? [] : [4, 6]);
        ctx.lineWidth = z.alt === 1000 ? 1.5 : 1;
        ctx.beginPath();
        ctx.moveTo(compact ? 44 : 68, zy);
        ctx.lineTo(w - (compact ? 10 : 14), zy);
        ctx.stroke();
        ctx.setLineDash([]);

        // Left altitude ruler
        ctx.font = "700 10.5px Inter, system-ui, sans-serif";
        ctx.fillStyle = z.color;
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText(`${z.alt}km`, compact ? 40 : 60, zy);

        // Right space layer label
        if (!compact && z.label) {
          ctx.textAlign = "right";
          ctx.font = "800 9.5px Inter, system-ui, sans-serif";
          ctx.fillStyle = z.color;
          ctx.fillText(z.label, w - 14, zy - 7);
          ctx.font = "600 9.5px Inter, system-ui, sans-serif";
          ctx.fillStyle = "rgba(255,255,255,0.48)";
          ctx.fillText(z.tier, w - 14, zy + 5);
        }
      }
      ctx.restore();

      // 9. Exhaust / smoke plume particles
      for (const p of this.exhaustParticles) {
        ctx.fillStyle = p.color;
        ctx.globalAlpha = clamp(p.alpha, 0, 1);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      // 10. Supernova burst particles
      for (const p of this.burstParticles) {
        ctx.fillStyle = p.color;
        ctx.globalAlpha = clamp(p.alpha, 0, 1);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      // 11. Draw every player's Rocket + launch trajectory beam + mission card
      const leftMargin = compact ? 54 : 84;
      const rightMargin = compact ? 54 : 132;
      const laneSpan = Math.max(120, w - leftMargin - rightMargin);

      for (const r of this.rockets) {
        const rx = leftMargin + r.laneFrac * laneSpan;
        const ry = this._altToY(r.currentAlt);
        const style = TIER_COLORS[r.tier] || TIER_COLORS.schooler;

        // Vertical glowing flight trail from Earth launchpad UP to current altitude!
        if (r.currentAlt > 8) {
          const beamGrad = ctx.createLinearGradient(rx, padY, rx, ry);
          beamGrad.addColorStop(0, "rgba(255,255,255,0.06)");
          beamGrad.addColorStop(1, style.border + "99");
          ctx.strokeStyle = beamGrad;
          ctx.lineWidth = 2.2;
          ctx.setLineDash([4, 4]);
          ctx.beginPath();
          ctx.moveTo(rx, padY + 10);
          ctx.lineTo(rx, ry + 14);
          ctx.stroke();
          ctx.setLineDash([]);
        }

        // Launchpad blast ring on Earth
        ctx.fillStyle = "rgba(148, 163, 184, 0.55)";
        ctx.fillRect(rx - 9, padY + 11, 18, 3);

        // Orbit arrival shockwave ring
        if (r.ripple > 0) {
          const rad = 14 + (1 - r.ripple) * 36;
          ctx.strokeStyle = style.glow;
          ctx.globalAlpha = r.ripple * 0.85;
          ctx.lineWidth = 2.2;
          ctx.beginPath();
          ctx.arc(rx, ry, rad, 0, Math.PI * 2);
          ctx.stroke();
          ctx.globalAlpha = 1;
        }

        // Pulsing cyan scanner ring while real-time accuracy verification is running!
        if (r.validating) {
          const pulse = (this.time * 1.4 + r.bobPhase) % 1;
          const scanR = 12 + pulse * 26;
          ctx.strokeStyle = "#22D3EE";
          ctx.globalAlpha = (1 - pulse) * 0.85;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(rx, ry, scanR, 0, Math.PI * 2);
          ctx.stroke();
          ctx.globalAlpha = 1;
        }

        // Stylized Space Rocket!
        this._drawRocket(
          ctx,
          rx,
          ry,
          r.playerColor || "#F43F5E",
          r.validating ? "rare" : r.tier,
          !r.landed && r.targetAlt > 0,
          this.time * 3.8 + r.bobPhase,
          r.tier === "invalid" && !r.validating
        );

        // Crown above farthest-flying rocket(s) once reached
        if (r.landed && r.isFarthest) {
          ctx.font = "16px serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("👑", rx, ry - 27 + Math.sin(this.time * 3) * 2);
        }

        // Mission telemetry card (Name, Answer, Live Altitude)
        const shownAnswer = r.matched
          ? r.canonical || r.rawAnswer
          : r.rawAnswer
          ? `"${r.rawAnswer}"`
          : "(no answer)";
        const nameText = truncate(r.playerName, compact ? 10 : 14);
        const ansText = truncate(shownAnswer + (r.spellCorrected ? " ✨" : ""), compact ? 13 : 18);
        const altNow = Math.round(r.currentAlt);
        const ptsText = r.validating
          ? "📡 Verifying…"
          : r.landed
          ? `${altNow} km · +${r.points}`
          : `${altNow} km ↑`;

        ctx.font = "700 11px Inter, system-ui, sans-serif";
        const w1 = ctx.measureText(nameText).width;
        ctx.font = "600 10.5px Inter, system-ui, sans-serif";
        const w2 = ctx.measureText(ansText).width;
        ctx.font = "800 10px Inter, system-ui, sans-serif";
        const w3 = ctx.measureText(ptsText).width;
        const boxW = clamp(Math.max(w1, w2, w3) + 18, 78, compact ? 118 : 150);
        const boxH = 44;

        // Place card cleanly below the rocket (or above if parked on the bottom launchpad)
        const nearBottom = ry > h - 110;
        const staggerY = this.rockets.length >= 5 && r.labelRow === 1 ? (nearBottom ? -14 : 14) : 0;
        let bx = clamp(rx - boxW / 2, 8, w - boxW - 8);
        let by = nearBottom ? ry - boxH - 24 + staggerY : ry + 20 + staggerY;
        by = clamp(by, 8, h - boxH - 8);

        ctx.save();
        roundRectPath(ctx, bx, by, boxW, boxH, 9);
        ctx.fillStyle = "rgba(9, 13, 30, 0.86)";
        ctx.fill();
        ctx.strokeStyle = r.validating ? "#22D3EE" : r.landed ? style.border : "rgba(255,255,255,0.28)";
        ctx.lineWidth = r.isFarthest && r.landed ? 2 : 1.25;
        ctx.stroke();

        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        ctx.font = "800 11px Inter, system-ui, sans-serif";
        ctx.fillStyle = "#FFFFFF";
        ctx.fillText(nameText, bx + boxW / 2, by + 5);

        ctx.font = "600 10px Inter, system-ui, sans-serif";
        ctx.fillStyle = r.matched ? "#E2E8F0" : "#94A3B8";
        ctx.fillText(ansText, bx + boxW / 2, by + 18);

        ctx.font = "800 10px Inter, system-ui, sans-serif";
        ctx.fillStyle = style.text;
        ctx.fillText(ptsText, bx + boxW / 2, by + 30);
        ctx.restore();
      }
    }
  }

  window.DeepDiveOcean = DeepDiveOcean;
  window.DeepOrbitLaunch = DeepDiveOcean;
})();
