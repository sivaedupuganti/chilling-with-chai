(() => {
  const STORAGE_KEY = "great_minds_session_v1";
  const THEME_STORAGE_KEY = "cwc_theme";

  const state = {
    view: "arcade", // 'arcade' | 'feedback' | 'bubble' | 'custom'
    clientId: null,
    theme: "light",
    customFrameGame: null, // { id, title, mode }
    arcadeGames: [],
    rankingDate: "",
    themes: {},
    roomCode: null,
    role: null,
    room: null,
    pendingJoinCode: "",
    pendingJoinPreview: null,
    pendingJoinEditCode: false,
    pendingJoinLoading: false,
    serverInfo: { baseUrl: window.location.origin },
    eventSource: null,
    clockOffsetMs: 0,
    draftAnswer: "",
    selectedGroupId: null,
    lastPhase: null,
    lastRound: null,
    lastTickSec: null,
    muted: false,
    showCustomPrompts: false,
    timerInterval: null,
    toastTimer: null,
    recentErrors: [],
  };

  function recordClientError(msg) {
    const clean = String(msg || "").replace(/[\r\n]+/g, " ").trim().slice(0, 200);
    if (!clean) return;
    if (state.recentErrors[state.recentErrors.length - 1] === clean) return;
    state.recentErrors.push(clean);
    if (state.recentErrors.length > 5) state.recentErrors.shift();
  }

  window.addEventListener("error", (e) => {
    const loc = e.lineno ? ` (line ${e.lineno})` : "";
    recordClientError(`${e.message || "Script error"}${loc}`);
  });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e?.reason;
    recordClientError(`Unhandled promise: ${(r && r.message) || r || "unknown"}`);
  });

  // --- Helpers ---
  function genId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "id-" + Math.random().toString(36).slice(2) + "-" + Date.now().toString(36);
  }

  function loadSession() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) return JSON.parse(raw);
    } catch {}
    return {};
  }

  function saveSession(patch) {
    const next = { ...loadSession(), ...patch };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {}
  }

  function clearRoomSession() {
    const prev = loadSession();
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          clientId: prev.clientId,
          lastName: prev.lastName || "",
          muted: state.muted,
        })
      );
    } catch {}
  }

  function getSavedTheme() {
    try {
      const saved = localStorage.getItem(THEME_STORAGE_KEY);
      if (saved === "dark" || saved === "light") return saved;
    } catch {}
    return null;
  }

  function getPreferredTheme() {
    const saved = getSavedTheme();
    if (saved) return saved;
    if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      return "dark";
    }
    return "light";
  }

  function updateThemeButton() {
    const themeBtn = document.getElementById("btn-theme");
    if (!themeBtn) return;
    const isDark = state.theme === "dark";
    themeBtn.textContent = isDark ? "☀️" : "🌙";
    const label = isDark ? "Switch to light mode" : "Switch to dark mode";
    themeBtn.title = label;
    themeBtn.setAttribute("aria-label", label);
    themeBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
  }

  function applyTheme(theme, persist = false) {
    const normalized = theme === "dark" ? "dark" : "light";
    state.theme = normalized;
    document.documentElement.dataset.theme = normalized;
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", normalized === "dark" ? "#0b1120" : "#F7F7F5");
    }
    if (persist) {
      try {
        localStorage.setItem(THEME_STORAGE_KEY, normalized);
      } catch {}
    }
    updateThemeButton();
  }

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    const clean = String(name || "?").trim();
    if (!clean) return "?";
    const parts = clean.split(/\s+/);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return clean.slice(0, 2).toUpperCase();
  }

  function templateLabel(t) {
    if (t === "trivia") return "Trivia";
    if (t === "prompt-vote") return "Prompt & Vote";
    if (t === "bubble-pop") return "Typing Arcade";
    if (t === "codenames") return "Team Word Grid";
    if (t === "starshot") return "Space Launch";
    if (t === "custom-code") return "AI Built Game";
    return "Word Match";
  }

  function getMe() {
    if (!state.room) return null;
    return state.room.players.find((p) => p.id === state.clientId) || null;
  }

  function showToast(msg, isError = false) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
  }

  // --- API Helpers ---
  async function apiFetch(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    if (res.status >= 500) {
      recordClientError(`HTTP ${res.status} on ${String(url).split("?")[0]}`);
    }
    return { ok: res.ok, status: res.status, data };
  }

  async function sendAction(payload) {
    try {
      const { ok, data } = await apiFetch("/api/action", {
        method: "POST",
        body: JSON.stringify({
          ...payload,
          clientId: state.clientId,
          code: state.roomCode || payload.code,
        }),
      });
      if (!ok) {
        if (data && (data.message || data.error)) showToast(data.message || data.error, true);
        return null;
      }
      if (data && data.room) {
        applyRoomState(data.room, null);
      }
      return data;
    } catch {
      recordClientError(`Network error on action:${payload?.type || "unknown"}`);
      showToast("Connection hiccup — check Wi-Fi.", true);
      return null;
    }
  }

  async function loadArcadeGames() {
    const { ok, data } = await apiFetch("/api/arcade/games");
    if (ok) {
      state.arcadeGames = data.games || [];
      state.themes = data.themes || {};
      state.rankingDate = data.rankingDate || "";
    }
  }

  // --- Feedback Context Provider (privacy-safe snapshot; player chooses what to keep/deselect) ---
  window.ChaiGetClientId = () => state.clientId || "";
  window.ChaiGetArcadeGames = () => state.arcadeGames || [];
  window.ChaiShowToast = (msg, isError) => showToast(msg, isError);
  window.ChaiContextProvider = () => {
    const ctx = {
      recentErrors: state.recentErrors.slice(-5),
    };
    if (state.room) {
      const me = getMe();
      ctx.gameId = state.room.gameId || "";
      ctx.gameTitle = state.room.gameTitle || "";
      ctx.template = state.room.template || "";
      ctx.role = state.room.isHost && !me ? "Host TV" : me ? "Player" : "Viewer";
      ctx.phase = state.room.phase || "";
      ctx.round = state.room.round || 0;
      ctx.roomCode = state.room.code || "";
      ctx.playerCount = (state.room.players || []).length;
      // Include only the public prompt text — never secret answers or Spymaster keys
      const pr = state.room.currentPrompt;
      if (pr && (pr.text || pr.word)) {
        ctx.promptText = String(pr.text || pr.word).slice(0, 200);
      }
    } else if (state.view === "bubble") {
      ctx.gameId = "bubble-hop";
      ctx.gameTitle = "Bubble Hop";
      ctx.template = "bubble-pop";
      ctx.role = "Solo";
    } else if (state.view === "custom" && state.customFrameGame) {
      ctx.gameId = state.customFrameGame.id || "";
      ctx.gameTitle = state.customFrameGame.title || "";
      ctx.template = "custom-code";
    } else if (state.pendingJoinCode) {
      ctx.roomCode = state.pendingJoinCode;
      if (state.pendingJoinPreview?.gameTitle) {
        ctx.gameTitle = state.pendingJoinPreview.gameTitle;
      }
    }
    return ctx;
  };

  // --- SSE ---
  function connectSSE() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    if (!state.roomCode || !state.clientId) return;

    const url = `/api/events?room=${encodeURIComponent(state.roomCode)}&clientId=${encodeURIComponent(
      state.clientId
    )}`;
    const es = new EventSource(url);
    state.eventSource = es;

    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "reconnect") {
          // Graceful Blue/Green handoff: silently reconnect SSE with tiny jitter
          if (state.eventSource === es) {
            es.close();
            state.eventSource = null;
            setTimeout(() => {
              if (state.roomCode && state.clientId && !state.eventSource) {
                connectSSE();
              }
            }, 250 + Math.floor(Math.random() * 500));
          }
          return;
        }
        if (msg.type === "session_expired") {
          disconnectRoom();
          showToast("That room ended. Pick a game to start a new one!");
          return;
        }
        if (msg.type === "state" && msg.room) {
          applyRoomState(msg.room, msg.event);
        }
      } catch {}
    };
  }

  function disconnectRoom() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    state.room = null;
    state.roomCode = null;
    state.role = null;
    state.selectedGroupId = null;
    state.draftAnswer = "";
    state.pendingJoinCode = "";
    state.pendingJoinPreview = null;
    state.pendingJoinEditCode = false;
    state.pendingJoinLoading = false;
    clearRoomSession();
    render();
  }

  function applyRoomState(room, eventName) {
    if (room.serverTime) {
      state.clockOffsetMs = room.serverTime - Date.now();
    }
    const prevPhase = state.lastPhase;
    const prevRound = state.lastRound;

    state.room = room;
    state.roomCode = room.code;
    state.lastPhase = room.phase;
    state.lastRound = room.round;

    if (window.ChaiFeedback?.isDrawerOpen() && (prevPhase !== room.phase || prevRound !== room.round)) {
      const phaseLabels = {
        lobby: "Back in Lobby",
        writing: `Round ${room.round} started`,
        voting: "Voting started",
        reveal: "Reveal started",
        scored: "Scores updated",
        finished: "Game finished",
      };
      window.ChaiFeedback.notifyGameUpdate(phaseLabels[room.phase] || "Game updated");
    }

    if (room.phase === "writing" && (prevPhase !== "writing" || prevRound !== room.round)) {
      const me = getMe();
      state.draftAnswer = me ? me.answer || "" : "";
      state.selectedGroupId = null;
      state.lastTickSec = null;
    }
    if (room.phase !== "reveal") {
      state.selectedGroupId = null;
    }

    if (eventName === "player_joined") window.soundFX.join();
    if (eventName === "answer_locked") window.soundFX.lock();
    if (eventName === "round_started" || eventName === "prompt_skipped") window.soundFX.roundStart();
    if (eventName === "reveal" || eventName === "voting_started") window.soundFX.reveal();
    if (eventName === "pair_match") {
      window.soundFX.pairMatch();
      launchConfetti(90);
    }
    if (eventName === "scored") window.soundFX.scored();
    if (eventName === "game_finished") {
      window.soundFX.win();
      launchConfetti(180);
    }

    render();
  }

  // --- Confetti ---
  function launchConfetti(count = 100) {
    const canvas = document.getElementById("confetti-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    const colors = ["#4F46E5", "#0D9488", "#E11D48", "#D97706", "#7C3AED", "#0284C7"];
    const particles = Array.from({ length: count }, () => ({
      x: Math.random() * canvas.width,
      y: -20 - Math.random() * canvas.height * 0.35,
      w: 7 + Math.random() * 7,
      h: 5 + Math.random() * 6,
      vx: -3 + Math.random() * 6,
      vy: 3 + Math.random() * 5,
      rot: Math.random() * Math.PI * 2,
      vr: -0.2 + Math.random() * 0.4,
      color: colors[Math.floor(Math.random() * colors.length)],
    }));

    let frame = 0;
    function step() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      let alive = 0;
      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        p.vy += 0.08;
        p.rot += p.vr;
        if (p.y < canvas.height + 30) alive++;
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      }
      frame++;
      if (alive > 0 && frame < 220) requestAnimationFrame(step);
      else ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    requestAnimationFrame(step);
  }

  // --- Timer updater ---
  function startTimerLoop() {
    if (state.timerInterval) clearInterval(state.timerInterval);
    state.timerInterval = setInterval(() => {
      if (!state.room || !["writing", "voting"].includes(state.room.phase) || !state.room.roundEndsAt) return;
      const nowServer = Date.now() + state.clockOffsetMs;
      const remainMs = Math.max(0, state.room.roundEndsAt - nowServer);
      const remainSec = Math.ceil(remainMs / 1000);
      const totalMs = (state.room.settings.timerSeconds || 45) * 1000;
      const pct = Math.max(0, Math.min(100, (remainMs / totalMs) * 100));

      const fill = document.getElementById("timer-fill");
      const num = document.getElementById("timer-num");
      const urgent = remainSec <= 10;
      if (fill) {
        fill.style.width = `${pct}%`;
        fill.classList.toggle("urgent", urgent);
      }
      if (num) {
        num.textContent = `${remainSec}s`;
        num.classList.toggle("urgent", urgent);
      }
      if (remainSec <= 5 && remainSec > 0 && state.lastTickSec !== remainSec) {
        state.lastTickSec = remainSec;
        if (state.room.isHost || state.role === "display") window.soundFX.tick();
      }
    }, 200);
  }

  // --- Topbar ---
  function updateTopbar() {
    const roomPill = document.getElementById("room-pill");
    const roundPill = document.getElementById("round-pill");
    const muteBtn = document.getElementById("btn-mute");
    const leaveBtn = document.getElementById("btn-leave");
    const editNameBtn = document.getElementById("btn-edit-name");
    const nameLabel = document.getElementById("my-name-label");
    const nameDot = document.getElementById("my-name-dot");
    const navArcade = document.getElementById("btn-nav-arcade");
    const navAdmin = document.getElementById("btn-nav-admin");
    const navReleases = document.getElementById("btn-nav-releases");
    const navFeedback = document.getElementById("btn-nav-feedback");
    const ingameFeedback = document.getElementById("btn-ingame-feedback");

    const inActiveGame = Boolean(state.room) || state.view === "bubble" || state.view === "custom";

    if (state.room) {
      roomPill.classList.remove("hidden");
      roomPill.textContent = `${state.room.gameIcon || "🎮"} ${state.room.code}`;
      leaveBtn.classList.remove("hidden");
      navArcade.classList.add("hidden");
      navAdmin?.classList.add("hidden");
      navReleases?.classList.add("hidden");
      navFeedback?.classList.add("hidden");
      ingameFeedback?.classList.remove("hidden");
      if (state.room.round > 0) {
        roundPill.classList.remove("hidden");
        if (state.room.template === "trivia" && state.room.settings?.lightningMode) {
          const activeTeams =
            state.room.lightningActiveTeams && state.room.lightningActiveTeams.length
              ? state.room.lightningActiveTeams
              : getTriviaTeamIds(state.room);
          const rpt = Math.max(1, Math.min(5, Number(state.room.settings.roundsPerTeam || 2)));
          const totalTurns = Math.max(1, activeTeams.length * rpt);
          const cycleRound = Math.min(rpt, Math.ceil(state.room.round / Math.max(1, activeTeams.length)));
          roundPill.textContent = `Round ${cycleRound}/${rpt} • Turn ${state.room.round}/${totalTurns}`;
        } else {
          roundPill.textContent = `Round ${state.room.round} • First to ${state.room.settings.targetScore}`;
        }
      } else {
        roundPill.classList.add("hidden");
      }
      const me = getMe();
      if (me) {
        editNameBtn.classList.remove("hidden");
        nameLabel.textContent = me.name;
        nameDot.style.background = me.color;
      } else {
        editNameBtn.classList.add("hidden");
      }
    } else {
      roomPill.classList.add("hidden");
      roundPill.classList.add("hidden");
      leaveBtn.classList.add("hidden");
      editNameBtn.classList.add("hidden");
      navArcade.classList.toggle("hidden", state.view === "arcade" && !state.pendingJoinCode);
      const hideOwnerNav = !state.isOwnerAdmin || Boolean(state.serverInfo?.isStaging) || inActiveGame;
      const adminTab =
        window.ChaiAdmin?.getActiveTab?.() ||
        ((window.location.hash || "").replace(/^#/, "").toLowerCase() === "releases" ? "releases" : "analytics");
      navAdmin?.classList.toggle("hidden", hideOwnerNav);
      navAdmin?.classList.toggle("is-active", state.view === "admin" && adminTab !== "releases");
      navReleases?.classList.toggle("hidden", hideOwnerNav);
      navReleases?.classList.toggle("is-active", state.view === "admin" && adminTab === "releases");
      navFeedback?.classList.toggle("hidden", inActiveGame);
      navFeedback?.classList.toggle("is-active", state.view === "feedback");
      ingameFeedback?.classList.toggle("hidden", !inActiveGame);
    }
    muteBtn.textContent = state.muted ? "🔇" : "🔊";
    updateThemeButton();
  }

  // --- Views: Arcade Hub ---
  let activeBubbleGame = null;
  let bubbleKeyHandler = null;
  let activeStarshotLaunch = null;
  let activeStarshotKey = "";

  function stopStarshotLaunch() {
    if (activeStarshotLaunch) {
      activeStarshotLaunch.destroy();
      activeStarshotLaunch = null;
    }
    activeStarshotKey = "";
  }

  function stopBubbleGame() {
    if (activeBubbleGame) {
      activeBubbleGame.destroy();
      activeBubbleGame = null;
    }
    if (bubbleKeyHandler) {
      window.removeEventListener("keydown", bubbleKeyHandler);
      bubbleKeyHandler = null;
    }
  }

  function renderBubbleView() {
    return `
      <section class="bubble-stage">
        <div class="bubble-hud">
          <div>Words: <span id="bh-popped">0</span>/25</div>
          <div>Score: <span id="bh-score">0</span></div>
          <div>Best: <span id="bh-best">0</span></div>
          <div>Lvl: <span id="bh-level">1</span></div>
          <div>Streak: <span id="bh-streak">0</span></div>
          <div id="bh-lives" style="font-size:1.15rem;">❤️❤️❤️</div>
          <button id="btn-bh-exit" class="btn btn-ghost btn-sm" style="min-height:36px;">← Arcade</button>
        </div>

        <div class="bubble-canvas-wrap">
          <canvas id="bubble-canvas"></canvas>
          <div id="bh-overlay" class="bubble-overlay">
            <h2>🫧 Bubble Hop</h2>
            <p style="max-width:420px; color:var(--ink-soft); margin:0;">
              Your stick figure stands on top of each floating bubble. Type the word inside before it pops!
            </p>
            <button id="btn-bh-start" class="btn btn-gold btn-lg">Start Game</button>
          </div>
        </div>

        <div class="bubble-input-bar">
          <input
            id="bh-mobile-input"
            class="dry-erase-input"
            type="text"
            placeholder="Type here (or just use keyboard)..."
            autocomplete="off"
            autocorrect="off"
            autocapitalize="characters"
            spellcheck="false"
          />
        </div>
      </section>
    `;
  }

  async function mountBubbleGame() {
    stopBubbleGame();
    let words = null;
    let bhOptions = {};
    try {
      const { ok, data } = await apiFetch("/api/arcade/game?id=bubble-hop");
      if (ok && data?.game?.content?.words) words = data.game.content.words;
      if (ok && data?.game?.settings?.bubbleColorMode) {
        bhOptions.bubbleColorMode = data.game.settings.bubbleColorMode;
      }
    } catch {}

    const canvas = document.getElementById("bubble-canvas");
    const overlay = document.getElementById("bh-overlay");
    const startBtn = document.getElementById("btn-bh-start");
    const mobileInput = document.getElementById("bh-mobile-input");
    if (!canvas || !window.BubbleHopGame) return;

    const updateHud = (info) => {
      const set = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
      set("bh-popped", info.popped);
      set("bh-score", info.score);
      set("bh-best", info.best);
      set("bh-level", info.level);
      set("bh-streak", info.streak);
      const livesEl = document.getElementById("bh-lives");
      if (livesEl) livesEl.textContent = "❤️".repeat(Math.max(0, info.lives)) + "🖤".repeat(Math.max(0, 3 - info.lives));
      if (mobileInput && mobileInput.value.toUpperCase() !== info.typed) {
        mobileInput.value = info.typed;
      }
      if (info.gameOver && overlay) {
        overlay.classList.remove("hidden");
        overlay.innerHTML = `
          <h2>${info.won ? "🎉 You Win!" : "Bubble Popped!"}</h2>
          <p style="margin:0; font-size:1.2rem; font-weight:800;">
            Score: ${info.score} • Best: ${info.best}
          </p>
          <p style="margin:0; color:var(--text-muted);">
            Popped ${info.popped}/${info.wordLimit || 25} words • Max streak ${info.maxStreak}
          </p>
          <button id="btn-bh-restart" class="btn btn-gold btn-lg">Play Again</button>
        `;
        document.getElementById("btn-bh-restart")?.addEventListener("click", () => {
          overlay.classList.add("hidden");
          activeBubbleGame.start();
          mobileInput?.focus();
        });
      }
    };

    activeBubbleGame = new window.BubbleHopGame(canvas, { onUpdate: updateHud }, words, bhOptions);

    const startGame = () => {
      window.soundFX.init();
      overlay?.classList.add("hidden");
      activeBubbleGame.start();
      mobileInput?.focus();
    };
    startBtn?.addEventListener("click", startGame);

    document.getElementById("btn-bh-exit")?.addEventListener("click", () => {
      stopBubbleGame();
      state.view = "arcade";
      render();
    });

    mobileInput?.addEventListener("input", () => {
      if (!activeBubbleGame || !activeBubbleGame.running) {
        mobileInput.value = "";
        return;
      }
      const val = mobileInput.value.toUpperCase().replace(/[^A-Z]/g, "");
      if (val.length > activeBubbleGame.typed.length) {
        const ch = val[val.length - 1];
        activeBubbleGame.handleChar(ch);
      } else if (val.length < activeBubbleGame.typed.length) {
        activeBubbleGame.handleBackspace();
      }
      mobileInput.value = activeBubbleGame.typed;
    });

    bubbleKeyHandler = (e) => {
      if (state.view !== "bubble" || !activeBubbleGame) return;
      if (window.ChaiFeedback?.isDrawerOpen()) return;
      if (e.target && e.target.id === "bh-mobile-input") return;
      if (e.key === "Enter" && !activeBubbleGame.running) {
        startGame();
        return;
      }
      if (e.key === "Backspace") {
        activeBubbleGame.handleBackspace();
        return;
      }
      if (/^[a-zA-Z]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
        activeBubbleGame.handleChar(e.key);
      }
    };
    window.addEventListener("keydown", bubbleKeyHandler);
  }

  function extractRoomCodeFromInput(raw) {
    const text = String(raw || "").trim();
    if (!text) return "";
    // Support pasting a full join link such as https://chillinwithchai.fun/?room=K7QP or /room/K7QP
    const queryMatch = text.match(/[?&](?:room|join)=([A-Za-z0-9]{1,6})/i);
    if (queryMatch) return queryMatch[1].toUpperCase().slice(0, 4);
    const pathMatch = text.match(/\/(?:room|play)\/([A-Za-z0-9]{1,6})(?:[/?#]|$)/i);
    if (pathMatch) return pathMatch[1].toUpperCase().slice(0, 4);
    return text.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 4);
  }

  function extractRoomCodeFromLocation() {
    const params = new URLSearchParams(window.location.search);
    const qRoom = params.get("room") || params.get("join") || "";
    if (qRoom) return extractRoomCodeFromInput(qRoom);
    const pathname = window.location.pathname || "";
    const m = pathname.match(/^\/(?:room|play)\/([^/?#]+)/i);
    if (m && m[1]) {
      try {
        return extractRoomCodeFromInput(decodeURIComponent(m[1]));
      } catch {
        return extractRoomCodeFromInput(m[1]);
      }
    }
    return "";
  }

  function buildJoinUrl(code) {
    const base = (state.serverInfo && state.serverInfo.baseUrl) || window.location.origin;
    return `${base}/?room=${encodeURIComponent(code)}`;
  }

  function displayJoinUrl(url) {
    return String(url || "").replace(/^https?:\/\//i, "");
  }

  function clearPendingJoin() {
    state.pendingJoinCode = "";
    state.pendingJoinPreview = null;
    state.pendingJoinEditCode = false;
    state.pendingJoinLoading = false;
  }

  let joinPreviewReqId = 0;

  async function loadJoinRoomPreview(code) {
    const clean = extractRoomCodeFromInput(code);
    if (!clean) {
      state.pendingJoinPreview = null;
      state.pendingJoinLoading = false;
      return;
    }
    const reqId = ++joinPreviewReqId;
    state.pendingJoinLoading = true;
    const { ok, data } = await apiFetch(`/api/room/preview?code=${encodeURIComponent(clean)}`);
    if (reqId !== joinPreviewReqId || state.pendingJoinCode !== clean || state.room) return;
    state.pendingJoinLoading = false;
    state.pendingJoinPreview = ok && data ? data : null;
    // Preserve typed name & focus when refreshing the join-by-link screen
    const nameEl = document.getElementById("join-name");
    const typedName = nameEl ? nameEl.value : null;
    const wasFocused = nameEl && document.activeElement === nameEl;
    const selStart = wasFocused ? nameEl.selectionStart : null;
    render();
    if (typedName !== null) {
      const nextName = document.getElementById("join-name");
      if (nextName) {
        nextName.value = typedName;
        if (wasFocused) {
          nextName.focus();
          if (selStart !== null) {
            try { nextName.setSelectionRange(selStart, selStart); } catch {}
          }
        }
      }
    }
  }

  function trackShareEvent(channel, context, room) {
    const payload = {
      event: "share_click",
      channel: String(channel || "unknown"),
      context: String(context || "lobby"),
      gameId: room?.gameId || "",
      roomCode: room?.code || "",
      ts: Date.now(),
    };
    try {
      if (typeof window.ChaiTrackEvent === "function") {
        window.ChaiTrackEvent("share_click", {
          gameId: payload.gameId,
          channel: payload.channel,
          context: payload.context,
        });
      }
      if (Array.isArray(window.dataLayer)) {
        window.dataLayer.push({
          event: "cwc_share_click",
          share_channel: payload.channel,
          share_context: payload.context,
          game_id: payload.gameId,
        });
      }
      if (typeof window.gtag === "function") {
        window.gtag("event", "share", {
          method: payload.channel,
          content_type: payload.context,
          item_id: payload.gameId,
        });
      }
      if (typeof window.ChaiAnalytics?.track === "function") {
        window.ChaiAnalytics.track("share_click", payload);
      }
      window.dispatchEvent(new CustomEvent("cwc:share", { detail: payload }));
    } catch {}
  }

  function buildInviteMessage(room) {
    const gameName = room?.gameTitle || "Chilling with Chai";
    const code = room?.code || "";
    const joinUrl = buildJoinUrl(code);
    return `We're playing ${gameName} on Chilling with Chai! Tap to join our room ${code} on your phone — free, no app needed: ${joinUrl}`;
  }

  function renderShareLinkBlock(room) {
    const joinUrl = buildJoinUrl(room.code);
    const shortUrl = displayJoinUrl(joinUrl);
    const inviteText = buildInviteMessage(room);
    const whatsappHref = `https://wa.me/?text=${encodeURIComponent(inviteText)}`;
    const smsHref = `sms:?&body=${encodeURIComponent(inviteText)}`;
    const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";
    return `
      <div class="share-link-box">
        <div class="share-link-label">Invite friends &amp; family in 1 tap</div>
        <button type="button" class="join-url-pill join-url-pill-btn" data-copy-join-link="true" title="Click to copy join link">
          <span class="join-url-text">${esc(shortUrl)}</span>
          <span class="join-url-copy-hint" aria-hidden="true">Copy</span>
        </button>
        <div class="share-link-actions">
          <a id="btn-share-whatsapp" class="btn btn-whatsapp btn-sm" href="${esc(whatsappHref)}" target="_blank" rel="noopener noreferrer">💬 WhatsApp</a>
          <a id="btn-share-sms" class="btn btn-sms btn-sm" href="${esc(smsHref)}">📱 SMS</a>
          <button id="btn-copy-link" type="button" class="btn btn-teal btn-sm" data-copy-join-link="true">🔗 Copy Join Link</button>
          ${canShare ? `<button id="btn-share-link" type="button" class="btn btn-ghost btn-sm">↗ Share</button>` : ""}
        </div>
      </div>
    `;
  }

  function bindShareLinkEvents(room) {
    if (!room || !room.code) return;
    const url = buildJoinUrl(room.code);
    const copyAction = async () => {
      let copied = false;
      try {
        await navigator.clipboard.writeText(url);
        copied = true;
      } catch {
        try {
          const ta = document.createElement("textarea");
          ta.value = url;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          copied = document.execCommand("copy");
          document.body.removeChild(ta);
        } catch {}
      }
      const btn = document.getElementById("btn-copy-link");
      if (copied && btn) {
        const orig = "🔗 Copy Join Link";
        btn.textContent = "✓ Join Link Copied!";
        btn.classList.add("is-copied");
        setTimeout(() => {
          const cur = document.getElementById("btn-copy-link");
          if (cur) {
            cur.textContent = orig;
            cur.classList.remove("is-copied");
          }
        }, 2200);
      }
      if (copied) {
        trackGrowthEvent("share_click", { gameId: room.gameId || "", channel: "copy_link" });
      }
      showToast(copied ? "Join link copied — send it to friends!" : url);
    };

    document.querySelectorAll("[data-copy-join-link]").forEach((el) => {
      el.addEventListener("click", copyAction);
    });

    document.getElementById("btn-share-link")?.addEventListener("click", async () => {
      trackGrowthEvent("share_click", { gameId: room.gameId || "", channel: "native_share" });
      try {
        await navigator.share({
          title: `Join ${room.gameTitle || "Chilling with Chai"}`,
          text: `Join my ${room.gameTitle || "party game"} room (${room.code}) on Chilling with Chai!`,
          url,
        });
      } catch (err) {
        if (err && err.name !== "AbortError") copyAction();
      }
    });

    document.getElementById("btn-share-whatsapp")?.addEventListener("click", () => {
      trackShareEvent("whatsapp", "lobby", room);
    });

    document.getElementById("btn-share-sms")?.addEventListener("click", () => {
      trackShareEvent("sms", "lobby", room);
    });
  }

  function renderJoinByLinkView() {
    const code = state.pendingJoinCode;
    const preview = state.pendingJoinPreview;
    const saved = loadSession();
    const defaultName = saved.lastName || "";
    const notFound = Boolean(preview && preview.exists === false);
    const isLive = Boolean(preview && preview.exists);
    const isFull = Boolean(isLive && preview.playerCount >= preview.maxPlayers);
    const showCodeInput = notFound || state.pendingJoinEditCode;

    let statusPill = `<span class="join-link-status"><span class="join-link-live-dot"></span>INVITE LINK • ROOM ${esc(code)}</span>`;
    let headingHtml = `<h1>Join Room <span>${esc(code)}</span></h1>`;
    let sublineHtml = `<p class="join-link-sub">Enter your name below to join your friend's live game.</p>`;
    let ctaLabel = `Join Room ${code} →`;

    if (isLive) {
      const pCount = Number(preview.playerCount || 0);
      const pWord = pCount === 1 ? "player" : "players";
      const phaseMsg =
        preview.phase === "lobby"
          ? pCount === 0
            ? "Host is waiting in the lobby — enter your name to jump in."
            : `${pCount} ${pWord} waiting in the lobby — enter your name to jump in.`
          : preview.phase === "finished"
          ? `Game just wrapped (${pCount} ${pWord}) — join for the next round!`
          : `Game in progress (${pCount} ${pWord}) — enter your name to jump right in.`;

      statusPill = `<span class="join-link-status is-live"><span class="join-link-live-dot"></span>LIVE ROOM • ${esc(preview.code)}</span>`;
      headingHtml = `
        <div class="join-link-game">
          <span class="join-link-game-icon" aria-hidden="true">${esc(preview.gameIcon || "🎮")}</span>
          <div>
            <h1>Join ${esc(preview.gameTitle || "Party Game")}</h1>
            ${preview.gameTagline ? `<div class="join-link-tagline">${esc(preview.gameTagline)}</div>` : ""}
          </div>
        </div>
      `;
      sublineHtml = `<p class="join-link-sub">${esc(phaseMsg)}</p>`;
      ctaLabel = `Join ${preview.gameTitle || "Game"} →`;
    } else if (notFound) {
      statusPill = `<span class="join-link-status is-expired">ROOM NOT FOUND • ${esc(code)}</span>`;
      headingHtml = `<h1>Room ${esc(code)} isn't active</h1>`;
      sublineHtml = `<p class="join-link-sub">This join link may have expired or the host closed the room. Enter another 4-letter code below, or browse games to host a new one.</p>`;
      ctaLabel = `Join Room →`;
    } else if (state.pendingJoinLoading) {
      sublineHtml = `<p class="join-link-sub">Connecting to room <strong>${esc(code)}</strong> — enter your name to jump right in.</p>`;
    }

    return `
      <section class="join-link-screen">
        <div class="join-link-card">
          ${statusPill}
          ${headingHtml}
          ${sublineHtml}
          ${isFull ? `<div class="join-link-warn">This room is currently full (${preview.maxPlayers}/${preview.maxPlayers} players).</div>` : ""}

          <form id="join-form" class="join-link-form">
            <div class="join-field">
              <label class="field-label" for="join-name">Your Name</label>
              <input
                id="join-name"
                class="text-input join-link-input"
                type="text"
                maxlength="18"
                placeholder="Enter your name"
                autocomplete="nickname"
                value="${esc(defaultName)}"
                required
              />
            </div>

            ${
              showCodeInput
                ? `<div class="join-field">
                     <label class="field-label" for="join-code">Room Code (or paste a join link)</label>
                     <input
                       id="join-code"
                       class="text-input code-input join-link-input"
                       type="text"
                       placeholder="4-LETTER CODE"
                       autocomplete="off"
                       autocapitalize="characters"
                       spellcheck="false"
                       value="${esc(code)}"
                       required
                     />
                   </div>`
                : `<div class="join-link-code-bar">
                     <div>
                       <span class="join-code-caption">Room Code</span>
                       <strong class="join-code-value">${esc(code)}</strong>
                     </div>
                     <button id="btn-edit-join-code" type="button" class="btn btn-ghost btn-sm">Change code</button>
                     <input id="join-code" type="hidden" value="${esc(code)}" />
                   </div>`
            }

            <button id="btn-join-submit" type="submit" class="btn btn-teal btn-lg join-link-submit" ${isFull ? "disabled" : ""}>
              ${esc(isFull ? "Room Full" : ctaLabel)}
            </button>
          </form>

          <div class="join-link-reassure">No account needed • Plays right in your browser</div>
        </div>

        <div class="join-link-footer">
          <span>Want to host your own game instead?</span>
          <button id="btn-browse-arcade" type="button" class="join-link-browse-btn">Browse all games →</button>
        </div>
      </section>
    `;
  }

  function renderArcadeHub() {
    if (state.pendingJoinCode) {
      return renderJoinByLinkView();
    }
    const saved = loadSession();
    const defaultName = saved.lastName || "";

    return `
      <section class="arcade-hub">
        <div class="arcade-hero">
          <div>
            <span class="hero-badge">TV • iPad • Phone Party Arcade</span>
            <h1>CHILLING WITH <span>CHAI</span></h1>
            <p>Host a party game on the TV, join a friend's room with a code or link, or help me improve with your ideas and bug reports.</p>
            <div class="hero-cta-row">
              <button id="btn-hero-host" type="button" class="btn btn-gold btn-sm">🎮 Host a Game</button>
              <button id="btn-hero-feedback" type="button" class="btn btn-teal btn-sm">💬 Help Me Improve</button>
            </div>
          </div>

          <form id="join-form" class="quick-join-card">
            <div class="quick-join-head">
              <span class="quick-join-title">🎟️ Join a Friend's Room</span>
              <span class="quick-join-sub">Enter the 4-letter code or paste an invite link</span>
            </div>
            <div class="quick-join-fields">
              <label class="quick-join-field">
                <span class="quick-join-label">Your name</span>
                <input id="join-name" class="text-input" type="text" maxlength="18" placeholder="e.g. Maya" autocomplete="nickname" value="${esc(defaultName)}" required />
              </label>
              <label class="quick-join-field quick-join-code-field">
                <span class="quick-join-label">Room code</span>
                <input id="join-code" class="text-input code-input" type="text" placeholder="ABCD" autocomplete="off" autocapitalize="characters" spellcheck="false" required />
              </label>
              <button id="btn-join-submit" type="submit" class="btn btn-teal btn-sm quick-join-btn">Join Room →</button>
            </div>
          </form>
        </div>

        <div class="arcade-ranking-bar">
          <div class="arcade-ranking-title">🔥 Popular Party Games</div>
          <span class="arcade-ranking-meta">Ranked by popularity • Updates daily</span>
        </div>

        <div id="arcade-games-grid" class="games-grid">
          ${state.arcadeGames
            .map((g, idx) => {
              const rank = Number(g.rank || idx + 1);
              const accent = g.themeColors?.accent || "#4F46E5";
              return `
                <article class="game-card" style="--card-accent:${esc(accent)}">
                  <div class="game-card-top">
                    <div class="game-card-top-left">
                      <span class="game-rank-pill ${rank <= 3 ? `is-top-${rank}` : ""}" title="Daily popularity rank #${rank}">#${rank}</span>
                      <span class="game-icon">${esc(g.icon)}</span>
                    </div>
                    <span class="template-badge">${esc(templateLabel(g.template))}</span>
                  </div>
                  <h3>${esc(g.title)}</h3>
                  <p>${esc(g.tagline)}</p>
                  <div class="game-meta-row">
                    <span>👥 ${g.minPlayers}–${g.maxPlayers}</span>
                    <span>⏱ ${g.settings?.timerSeconds ? g.settings.timerSeconds + "s" : "No timer"}</span>
                    <span>v${g.version}</span>
                  </div>
                  <div class="game-card-actions">
                    ${
                      g.template === "bubble-pop"
                        ? `<button class="btn btn-gold btn-sm" style="flex:1;" data-play-game="${esc(g.id)}" data-game-template="bubble-mp">Host Live</button>
                           <button class="btn btn-teal btn-sm" data-play-game="${esc(g.id)}" data-game-template="bubble-pop">Solo</button>`
                        : `<button class="btn btn-gold btn-sm" style="flex:1;" data-play-game="${esc(g.id)}" data-game-template="${esc(g.template)}">Host Live</button>`
                    }
                  </div>
                </article>
              `;
            })
            .join("")}
          <article id="card-feedback-hub" class="game-card create-game-card" role="button" tabindex="0" aria-label="Help me improve Chilling with Chai">
            <div class="game-card-top">
              <span class="create-icon-pill" aria-hidden="true">💬</span>
              <span class="create-badge">Feedback</span>
            </div>
            <h3>Help Me Improve</h3>
            <p>Suggest a new game, ask for a feature, or flag a bug — similar asks get upvoted automatically.</p>
            <div class="create-card-steps">
              <span>Ideas</span><span>•</span><span>Bugs</span><span>•</span><span>1-Tap Upvote</span>
            </div>
            <div class="game-card-actions" style="margin-top:auto;">
              <span class="create-card-cta">Share an Idea or Bug →</span>
            </div>
          </article>
        </div>
      </section>
    `;
  }

  // --- Shared Room Views ---
  function renderCueCard(prompt, previewWord = "") {
    if (!prompt) return "";
    const hasWord = Boolean(previewWord && previewWord.trim());
    const blankHtml = `<span class="cue-blank ${hasWord ? "filled" : ""}" id="cue-blank-preview">${
      hasWord ? esc(previewWord.trim().toUpperCase()) : "&nbsp;"
    }</span>`;
    const wordHtml = `<span class="cue-word">${esc(prompt.word || "")}</span>`;
    return `
      <div class="cue-card">
        <div class="cue-card-eyebrow">Complete the phrase <span class="cue-spell-badge">✨ Auto Spell-Check On</span></div>
        <div class="cue-phrase">
          ${prompt.blank === "before" ? `${blankHtml} ${wordHtml}` : `${wordHtml} ${blankHtml}`}
        </div>
      </div>
    `;
  }

  const TEAM_META = {
    red: { label: "Red", icon: "🔴", bg: "#fff1f2", border: "#fda4af", pillBg: "#ffe4e6", ink: "#be123c", scoreInk: "#9f1239" },
    blue: { label: "Blue", icon: "🔵", bg: "#eff6ff", border: "#93c5fd", pillBg: "#dbeafe", ink: "#1d4ed8", scoreInk: "#1e40af" },
    green: { label: "Green", icon: "🟢", bg: "#ecfdf5", border: "#6ee7b7", pillBg: "#d1fae5", ink: "#047857", scoreInk: "#065f46" },
    amber: { label: "Gold", icon: "🟡", bg: "#fffbeb", border: "#fcd34d", pillBg: "#fef3c7", ink: "#b45309", scoreInk: "#92400e" },
  };

  function getTriviaTeamIds(room) {
    if (room?.teamScores) return Object.keys(room.teamScores).filter((t) => TEAM_META[t]);
    const count = Math.max(2, Math.min(4, Number(room?.settings?.teamCount || 2)));
    return ["red", "blue", "green", "amber"].slice(0, count);
  }

  function renderTeamBadge(team) {
    const m = TEAM_META[team];
    if (!m) return "";
    return `<span style="display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;font-size:0.68rem;font-weight:800;letter-spacing:0.04em;margin-left:5px;background:${m.pillBg};color:${m.ink};">${m.label.toUpperCase()}</span>`;
  }

  function renderTeamScoreBanner(room) {
    if (!room.teamScores) return "";
    const teamIds = getTriviaTeamIds(room);
    return `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;width:100%;max-width:720px;margin:0 auto 12px;">
        ${teamIds
          .map((t) => {
            const m = TEAM_META[t];
            const score = Number(room.teamScores[t] || 0);
            const active = room.activeTurnTeam === t;
            return `
              <div style="background:${m.bg};border:${active ? "2.5px" : "1.5px"} solid ${active ? m.ink : m.border};border-radius:14px;padding:10px 14px;display:flex;justify-content:space-between;align-items:center;">
                <span style="font-weight:800;color:${m.ink};font-size:0.84rem;">${m.icon} ${m.label.toUpperCase()}${active ? " ⚡" : ""}</span>
                <strong style="font-size:1.3rem;color:${m.scoreInk};">${score}</strong>
              </div>
            `;
          })
          .join("")}
      </div>
    `;
  }

  function renderTriviaModifierPills(room) {
    if (room.template !== "trivia") return "";
    const s = room.settings || {};
    const pills = [];
    if (s.teamMode) {
      const tc = Math.max(2, Math.min(4, Number(s.teamCount || 2)));
      pills.push(`<span class="pill" style="background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;">${tc} Teams</span>`);
    } else if (s.allowModeSwitch) {
      pills.push(`<span class="pill" style="background:#ecfdf5;color:#047857;border:1px solid #a7f3d0;">🏃 Solo Sprint</span>`);
    }
    if (s.lightningMode) {
      const rpt = Math.max(1, Math.min(5, Number(s.roundsPerTeam || 2)));
      pills.push(`<span class="pill" style="background:#fef3c7;color:#92400e;border:1px solid #fcd34d;">⚡ Team Blitz (${s.timerSeconds || 30}s × ${rpt} ${rpt === 1 ? "round" : "rounds"}/team)</span>`);
    }
    if (s.scribeMode) pills.push(`<span class="pill" style="background:#f5f3ff;color:#6d28d9;border:1px solid #ddd6fe;">📝 1 Scribe per Team</span>`);
    if (s.alternatingTurns && !s.lightningMode) pills.push(`<span class="pill" style="background:#ecfdf5;color:#047857;border:1px solid #a7f3d0;">⇄ Alternating Turns</span>`);
    if (s.speedBonus && !s.lightningMode) pills.push(`<span class="pill" style="background:#fef3c7;color:#92400e;border:1px solid #fcd34d;">⚡ +1 Speed Bonus</span>`);
    if (s.streakBonus) pills.push(`<span class="pill" style="background:#ffe4e6;color:#be123c;border:1px solid #fda4af;">🔥 +1 Streak Bonus (3+)</span>`);
    if (s.audioMode) pills.push(`<span class="pill" style="background:#eef2ff;color:#4338ca;border:1px solid #c7d2fe;">🎵 Song Clips (Host screen)</span>`);
    if (!pills.length) return "";
    return `<div style="display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 4px;">${pills.join("")}</div>`;
  }

  // --- Host-screen-only Song Preview Audio Controller ---
  let hostAudioEl = null;
  let hostAudioStopTimer = null;
  let hostAudioLastPromptKey = "";

  function stopHostAudio() {
    if (hostAudioStopTimer) {
      clearTimeout(hostAudioStopTimer);
      hostAudioStopTimer = null;
    }
    if (hostAudioEl) {
      try {
        hostAudioEl.pause();
        hostAudioEl.currentTime = 0;
      } catch {}
    }
  }

  function playHostAudio(url, clipSeconds = 15, onStateChange = null) {
    if (!url) return;
    stopHostAudio();
    if (!hostAudioEl) {
      hostAudioEl = new Audio();
      hostAudioEl.preload = "auto";
    }
    if (hostAudioEl.src !== url) {
      hostAudioEl.src = url;
    }
    hostAudioEl.currentTime = 0;
    const durMs = Math.max(5, Math.min(30, Number(clipSeconds || 15))) * 1000;
    const p = hostAudioEl.play();
    if (p && typeof p.then === "function") {
      p.then(() => {
        if (onStateChange) onStateChange("playing");
        hostAudioStopTimer = setTimeout(() => {
          stopHostAudio();
          if (onStateChange) onStateChange("ended");
        }, durMs);
      }).catch(() => {
        if (onStateChange) onStateChange("blocked");
      });
    }
  }

  function renderHostAudioCard(room, isReveal = false) {
    const pr = room?.currentPrompt;
    if (!pr || !pr.hasAudio) return "";
    if (!room.isHost) {
      if (isReveal) {
        return pr.songTitle
          ? `<div style="margin:6px auto 10px;padding:8px 14px;border-radius:12px;background:#eef2ff;border:1px solid #c7d2fe;color:#4338ca;font-size:0.86rem;font-weight:700;display:inline-flex;align-items:center;gap:6px;">🎵 ${esc(pr.songTitle)}${pr.artistName ? ` — ${esc(pr.artistName)}` : ""}</div>`
          : "";
      }
      return `
        <div style="margin:0 auto 10px;padding:10px 16px;border-radius:14px;background:#eef2ff;border:1.5px solid #c7d2fe;color:#3730a3;font-size:0.9rem;font-weight:700;text-align:center;max-width:520px;">
          🔊 Listen to the tune playing on the Host screen and pick the movie!
        </div>
      `;
    }
    const secs = Number(pr.clipSeconds || 15);
    return `
      <div style="margin:0 auto 10px;padding:12px 16px;border-radius:14px;background:#eef2ff;border:1.5px solid #a5b4fc;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;max-width:560px;width:100%;">
        <div style="display:flex;flex-direction:column;gap:2px;">
          <strong style="color:#3730a3;font-size:0.9rem;">🎵 ${isReveal && pr.songTitle ? `${esc(pr.songTitle)}${pr.artistName ? ` — ${esc(pr.artistName)}` : ""}` : "Host Screen Audio"}</strong>
          <span id="host-audio-status" style="font-size:0.76rem;color:#4f46e5;">${secs}s song preview • plays on Host screen only</span>
        </div>
        <div style="display:flex;gap:6px;">
          <button type="button" id="btn-host-audio-play" class="btn btn-gold btn-sm">▶ ${isReveal ? "Replay Song" : "Play Tune"}</button>
          <button type="button" id="btn-host-audio-stop" class="btn btn-ghost btn-sm">⏹ Stop</button>
        </div>
      </div>
    `;
  }

  function renderLeaderboard(room) {
    const topScore = room.players.length ? room.players[0].score : 0;
    const isLightning = room.template === "trivia" && Boolean(room.settings?.lightningMode);
    const target = isLightning ? Math.max(10, topScore) : (room.settings.targetScore || 25);
    return `
      ${renderTeamScoreBanner(room)}
      <div class="leaderboard">
        ${room.players
          .map((p, idx) => {
            const pct = Math.min(100, (p.score / target) * 100);
            const isLeader = p.score > 0 && p.score === topScore;
            const bonusTags = [];
            if (p.lastSpeedBonus) bonusTags.push("⚡ Speed");
            if (p.lastStreakBonus) bonusTags.push("🔥 Streak");
            const isStarshot = room.template === "starshot";
            const deltaHtml =
              p.lastDelta > 0
                ? `<span class="delta-pill ${p.lastDelta >= 60 || (!isStarshot && p.lastDelta >= 3) ? "plus3" : "plus1"}">+${p.lastDelta}${
                    isStarshot
                      ? ` (${(p.lastDelta * 10).toLocaleString()} km${p.lastTier === "supernova" ? " 🌟 SUPERNOVA!" : ""})`
                      : room.template === "blank-slate" && p.lastDelta === 3
                      ? " GREAT MINDS!"
                      : bonusTags.length
                      ? " " + bonusTags.join(" ")
                      : ""
                  }</span>`
                : "";
            const streakPill = room.template === "trivia" && p.streak >= 2 && room.settings?.streakBonus
              ? `<span style="font-size:0.72rem;font-weight:700;color:#d97706;margin-left:6px;">🔥${p.streak}</span>`
              : "";
            const teamPill = room.teamScores ? renderTeamBadge(p.team) : "";
            return `
              <div class="lb-row ${isLeader ? "leader" : ""}">
                <div class="lb-rank">${idx + 1}</div>
                <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                <div class="lb-info">
                  <div class="lb-name"><span>${esc(p.name)}${teamPill}${streakPill}</span>${deltaHtml}</div>
                  <div class="lb-bar"><div class="lb-bar-fill" style="width:${pct}%; background:${esc(p.color)}"></div></div>
                </div>
                <div class="lb-score">${p.score}${isStarshot ? `<span class="ss-lb-alt">${(p.score * 10).toLocaleString()} km</span>` : ""}</div>
              </div>
            `;
          })
          .join("")}
      </div>
    `;
  }

  function renderHostJoinCta(me, subtitle) {
    if (me) {
      return `<div class="host-playing-badge">✓ Playing as <strong>${esc(me.name)}</strong></div>`;
    }
    const savedName = (loadSession().lastName || "").trim();
    return `
      <div class="host-join-cta" role="region" aria-label="Join as a player">
        <div class="host-join-cta-head">
          <span class="host-join-cta-icon" aria-hidden="true">🎮</span>
          <div>
            <div class="host-join-cta-title">Want to play from this device?</div>
            <div class="host-join-cta-sub">${esc(subtitle)}</div>
          </div>
        </div>
        <form id="host-join-form" class="inline-join-form">
          <input id="host-join-name" class="text-input" type="text" maxlength="18" placeholder="Enter your name" value="${esc(savedName)}" required />
          <button type="submit" class="btn btn-teal">Join Game →</button>
        </form>
      </div>
    `;
  }

  function bindHostJoinForm() {
    document.getElementById("host-join-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const nameInput = document.getElementById("host-join-name");
      const name = (nameInput?.value || "").trim();
      if (!name) return;
      state.playerName = name;
      saveSession({ lastName: name });
      await sendAction({ type: "join_as_player", name });
    });
  }

  function renderLobby(room) {
    const me = getMe();
    const joinUrl = buildJoinUrl(room.code);
    const qrSvg = window.renderQRSvg ? window.renderQRSvg(joinUrl, 200) : "";
    const canStart = room.players.length >= 2;
    const isTriviaModeSwitch = room.template === "trivia" && Boolean(room.settings?.allowModeSwitch);
    const isTeamBlitz = room.template === "trivia" && Boolean(room.settings?.lightningMode);
    const timerOptions = isTeamBlitz
      ? [
          { v: 30, label: "30s" },
          { v: 45, label: "45s" },
          { v: 60, label: "60s" },
        ]
      : isTriviaModeSwitch
      ? [
          { v: 15, label: "15s" },
          { v: 20, label: "20s" },
          { v: 25, label: "25s" },
          { v: 30, label: "30s" },
          { v: 0, label: "Off" },
        ]
      : [
          { v: 0, label: "Off" },
          { v: 20, label: "20s" },
          { v: 30, label: "30s" },
          { v: 45, label: "45s" },
          { v: 60, label: "60s" },
        ];

    return `
      <section class="lobby-grid">
        <div class="qr-card">
          <div class="qr-label">${esc(room.gameIcon || "🎮")} ${esc(room.gameTitle || "Arcade Game")}</div>
          <div class="qr-box">${qrSvg}</div>
          <div class="qr-label">Scan QR or enter room code</div>
          <div class="room-code-huge">${esc(room.code)}</div>
          ${renderShareLinkBlock(room)}
        </div>

        <div class="lobby-main">
          <div class="panel-card">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
              <h2>Players (${room.players.length})</h2>
              <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
                ${me ? `<div class="host-playing-badge">✓ Playing as <strong>${esc(me.name)}</strong></div>` : ""}
                ${room.isPreview ? `<button id="btn-add-bots" class="btn btn-ghost btn-sm">🤖 + Simulate Players</button>` : ""}
              </div>
            </div>
            ${!me ? renderHostJoinCta(me, "Enter your name to join this game right here as a player.") : ""}
            ${
              room.template === "trivia" && room.settings?.teamMode
                ? (() => {
                    const teamIds = getTriviaTeamIds(room);
                    const renderTeamCol = (team) => {
                      const m = TEAM_META[team];
                      const players = room.players.filter((p) => p.team === team);
                      const nextTeam = teamIds[(teamIds.indexOf(team) + 1) % teamIds.length];
                      const nextMeta = TEAM_META[nextTeam];
                      const isMyTeam = me && me.team === team;
                      return `
                        <div style="background:${m.bg};border:1.5px solid ${m.border};border-radius:14px;padding:12px;">
                          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
                            <strong style="color:${m.ink};font-size:0.9rem;">${m.icon} ${m.label} Team (${players.length})</strong>
                            ${
                              me
                                ? `<button class="btn btn-sm" data-trivia-team="${team}" style="background:${isMyTeam ? m.ink : "#fff"};color:${isMyTeam ? "#fff" : m.ink};border:1px solid ${m.border};padding:4px 10px;font-size:0.75rem;" ${isMyTeam ? "disabled" : ""}>${isMyTeam ? "Your Team ✓" : `Join ${m.label}`}</button>`
                                : ""
                            }
                          </div>
                          ${
                            players.length === 0
                              ? `<div style="font-size:0.8rem;color:var(--text-muted);padding:6px 0;">No players yet</div>`
                              : `<div style="display:flex;flex-direction:column;gap:6px;">
                                  ${players
                                    .map(
                                      (p) => `
                                    <div style="display:flex;align-items:center;gap:8px;background:#fff;border:1px solid var(--border);border-radius:10px;padding:6px 8px;">
                                      <div class="avatar-dot" style="width:26px;height:26px;font-size:0.68rem;background:${esc(p.color)}">${esc(initials(p.name))}</div>
                                      <span style="flex:1;font-size:0.84rem;font-weight:700;color:var(--ink);">${esc(p.name)}${
                                        room.settings?.scribeMode && p.teamRole === "scribe"
                                          ? `<span style="display:inline-flex;align-items:center;padding:1px 6px;border-radius:999px;font-size:0.66rem;font-weight:800;margin-left:6px;background:#f5f3ff;color:#6d28d9;border:1px solid #ddd6fe;">📝 SCRIBE</span>`
                                          : ""
                                      }${p.connected ? "" : " (reconnecting)"}</span>
                                      ${
                                        room.settings?.scribeMode && p.teamRole !== "scribe" && (room.isHost || (me && me.team === p.team))
                                          ? `<button class="btn btn-ghost btn-sm" data-trivia-scribe="${esc(p.id)}" title="Make team Scribe" style="padding:2px 7px;font-size:0.7rem;">Make Scribe</button>`
                                          : ""
                                      }
                                      ${
                                        room.isHost
                                          ? `<button class="btn btn-ghost btn-sm" data-trivia-team="${nextTeam}" data-trivia-player="${esc(p.id)}" title="Move to ${nextMeta.label} Team" style="padding:2px 7px;font-size:0.72rem;">⇄ ${nextMeta.label}</button>`
                                          : ""
                                      }
                                      ${
                                        room.isHost && p.id !== state.clientId
                                          ? `<button class="kick-btn" data-kick-id="${esc(p.id)}" title="Remove">✕</button>`
                                          : ""
                                      }
                                    </div>
                                  `
                                    )
                                    .join("")}
                                </div>`
                          }
                        </div>
                      `;
                    };
                    return `
                      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-top:8px;">
                        <span style="font-size:0.8rem;color:var(--text-muted);">Players are auto-balanced across ${teamIds.length} teams — tap <strong>Join</strong> on any team to switch.</span>
                        ${room.isHost && room.players.length >= 2 ? `<button id="trivia-shuffle-btn" class="btn btn-ghost btn-sm">⇄ Shuffle Teams</button>` : ""}
                      </div>
                      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-top:10px;">
                        ${teamIds.map(renderTeamCol).join("")}
                      </div>
                    `;
                  })()
                : room.players.length === 0
                ? `<p>Waiting for players to scan the QR code or enter <strong>${esc(room.code)}</strong>...</p>`
                : `<div class="player-grid">
                    ${room.players
                      .map(
                        (p) => `
                      <div class="player-chip ${p.connected ? "" : "disconnected"}">
                        <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                        <div class="player-meta">
                          <div class="player-name">${esc(p.name)}</div>
                          <div class="player-sub">${p.connected ? "Ready" : "Reconnecting..."}</div>
                        </div>
                        ${
                          room.isHost && p.id !== state.clientId
                            ? `<button class="kick-btn" data-kick-id="${esc(p.id)}" title="Remove">✕</button>`
                            : ""
                        }
                      </div>
                    `
                      )
                      .join("")}
                  </div>`
            }
          </div>

          ${
            room.isHost
              ? `<div class="panel-card">
                   <h2>${esc(room.gameTitle)} Settings</h2>
                   <p>${esc(room.gameTagline)}</p>
                   ${renderTriviaModifierPills(room)}
                   <div class="settings-row">
                     ${
                       isTriviaModeSwitch
                         ? `<div class="seg-group">
                              <span class="field-label">Play Mode</span>
                              <div class="seg-buttons">
                                <button class="seg-btn ${!room.settings.teamMode ? "active" : ""}" data-trivia-play-mode="solo">🏃 Solo Sprint</button>
                                <button class="seg-btn ${room.settings.teamMode ? "active" : ""}" data-trivia-play-mode="team">⚡ Team Blitz</button>
                              </div>
                            </div>`
                         : ""
                     }
                     ${
                       isTeamBlitz
                         ? `<div class="seg-group">
                              <span class="field-label">Teams</span>
                              <div class="seg-buttons">
                                ${[2, 3, 4]
                                  .map(
                                    (val) => `<button class="seg-btn ${(room.settings.teamCount || 2) === val ? "active" : ""}" data-trivia-team-count="${val}">${val}</button>`
                                  )
                                  .join("")}
                              </div>
                            </div>
                            <div class="seg-group">
                              <span class="field-label">Rounds per Team</span>
                              <div class="seg-buttons">
                                ${[1, 2, 3, 4, 5]
                                  .map(
                                    (val) => `<button class="seg-btn ${(room.settings.roundsPerTeam || 2) === val ? "active" : ""}" data-trivia-rounds-per-team="${val}">${val}</button>`
                                  )
                                  .join("")}
                              </div>
                            </div>`
                         : `<div class="seg-group">
                              <span class="field-label">${
                                room.template === "bubble-pop"
                                  ? "Words to Win"
                                  : room.template === "starshot"
                                  ? "Points to Win (×10 km)"
                                  : "Points to Win"
                              }</span>
                              <div class="seg-buttons">
                                ${(room.template === "starshot" ? [250, 350, 500, 700] : [10, 15, 25, 35])
                                  .map(
                                    (val) => `<button class="seg-btn ${room.settings.targetScore === val ? "active" : ""}" data-target-score="${val}">${val}</button>`
                                  )
                                  .join("")}
                              </div>
                            </div>`
                     }
                     <div class="seg-group">
                       <span class="field-label">${isTeamBlitz ? "Turn Duration" : "Round Timer"}</span>
                       <div class="seg-buttons">
                         ${timerOptions
                           .map(
                             (opt) => `<button class="seg-btn ${room.settings.timerSeconds === opt.v ? "active" : ""}" data-timer-sec="${opt.v}">${opt.label}</button>`
                           )
                           .join("")}
                       </div>
                     </div>
                     ${
                       room.template === "starshot"
                         ? `<div class="seg-group">
                              <span class="field-label">Live Fact-Check (New Answers)</span>
                              <div class="seg-buttons">
                                <button class="seg-btn ${room.settings.liveValidation !== false ? "active" : ""}" data-live-val="true">🛰️ On</button>
                                <button class="seg-btn ${room.settings.liveValidation === false ? "active" : ""}" data-live-val="false">Off</button>
                              </div>
                            </div>`
                         : ""
                     }
                   </div>
                   <button id="btn-start-game" class="btn btn-gold btn-lg" ${canStart ? "" : "disabled"}>
                     ${canStart ? "Start Game →" : "Need at least 2 players"}
                   </button>
                 </div>`
              : `<div class="panel-card lobby-waiting-card">
                   <div class="lobby-waiting-head">
                     <span class="lobby-waiting-icon" aria-hidden="true">${esc(room.gameIcon || "🎮")}</span>
                     <div>
                       <h2>${esc(room.gameTitle)}</h2>
                       <p>${esc(room.gameTagline)}</p>
                     </div>
                   </div>
                   ${renderTriviaModifierPills(room)}
                   <div class="lobby-waiting-status">
                     <span class="join-link-live-dot" aria-hidden="true"></span>
                     <span>You're in! Waiting for the host to start the game…</span>
                   </div>
                 </div>`
          }
        </div>
      </section>
    `;
  }

  function renderStickSvg(color, eliminated = false) {
    return `
      <svg width="46" height="44" viewBox="0 0 46 44" aria-hidden="true" style="display:block; margin-bottom:-4px;">
        <circle cx="23" cy="9" r="7" fill="${esc(eliminated ? "#94a3b8" : color)}" stroke="#111827" stroke-width="2"/>
        <line x1="23" y1="16" x2="23" y2="31" stroke="#111827" stroke-width="3.2" stroke-linecap="round"/>
        <line x1="23" y1="21" x2="11" y2="${eliminated ? 28 : 16}" stroke="#111827" stroke-width="3" stroke-linecap="round"/>
        <line x1="23" y1="21" x2="35" y2="${eliminated ? 28 : 16}" stroke="#111827" stroke-width="3" stroke-linecap="round"/>
        <line x1="23" y1="31" x2="15" y2="42" stroke="#111827" stroke-width="3" stroke-linecap="round"/>
        <line x1="23" y1="31" x2="31" y2="42" stroke="#111827" stroke-width="3" stroke-linecap="round"/>
      </svg>
    `;
  }

  function renderBubbleMultiplayer(room) {
    const me = getMe();
    const aliveCount = room.players.filter((p) => !p.eliminated).length;
    const isSpectator = !me;

    if (isSpectator || me.eliminated) {
      return `
        <section class="stage-stack">
          <div class="reveal-banner">
            <h2>🫧 Last Stick Standing</h2>
            <p>${aliveCount} of ${room.players.length} stick figures still standing!${me?.eliminated ? " You fell — cheer on the remaining players!" : ""}</p>
          </div>
          <div class="arena-grid">
            ${room.players
              .map(
                (p) => `
              <div class="arena-card ${p.eliminated ? "eliminated" : ""}" style="border-color:${esc(p.eliminated ? "var(--border)" : p.color)}">
                <div class="arena-meta">
                  <span style="color:var(--ink);">${esc(p.name)}</span>
                  <span>${p.eliminated ? "OUT" : "❤️".repeat(Math.max(0, p.lives))}</span>
                </div>
                <div class="arena-stick-wrap">
                  ${renderStickSvg(p.color, p.eliminated)}
                  <div class="arena-bubble-circle">${p.eliminated ? "POPPED!" : esc(p.currentWord || "...")}</div>
                </div>
                <div class="arena-meta">
                  <span>Score: ${p.score}</span>
                  <span>${p.popped || 0} popped${p.streak >= 3 ? ` • 🔥${p.streak}` : ""}</span>
                </div>
              </div>
            `
              )
              .join("")}
          </div>
        </section>
      `;
    }

    return `
      <section class="bubble-stage">
        <div class="bubble-hud">
          <div>Words: <span id="bh-mp-popped">${me.popped || 0}</span>/${room.settings.targetScore || 25}</div>
          <div>Score: <span id="bh-mp-score">${me.score}</span></div>
          <div>Streak: <span id="bh-mp-streak">${me.streak || 0}</span></div>
          <div>${"❤️".repeat(Math.max(0, me.lives))}${"🖤".repeat(Math.max(0, 3 - me.lives))}</div>
          <div class="pill pill-round">${aliveCount} alive</div>
        </div>
        <div class="bubble-canvas-wrap">
          <canvas id="bubble-mp-canvas"></canvas>
        </div>
        <div class="bubble-input-bar">
          <input
            id="bh-mp-input"
            class="dry-erase-input"
            type="text"
            placeholder="Type the word inside the bubble..."
            autocomplete="off"
            autocorrect="off"
            autocapitalize="characters"
            spellcheck="false"
          />
        </div>
        <div id="bh-mp-opponents" class="player-grid">
          ${room.players
            .map(
              (p) => `
            <div class="player-chip ${p.eliminated ? "disconnected" : ""}">
              <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
              <div class="player-meta">
                <div class="player-name">${esc(p.name)}</div>
                <div class="player-sub">${p.eliminated ? "OUT" : `${"❤️".repeat(Math.max(0, p.lives))} • ${p.score} pts`}</div>
              </div>
            </div>
          `
            )
            .join("")}
        </div>
      </section>
    `;
  }

  let mpBubbleWord = "";
  function mountBubbleMultiplayer() {
    const room = state.room;
    const me = getMe();
    const canvas = document.getElementById("bubble-mp-canvas");
    const mobileInput = document.getElementById("bh-mp-input");
    if (!room || !me || me.eliminated || !canvas || !window.BubbleHopGame) {
      stopBubbleGame();
      mpBubbleWord = "";
      return;
    }

    if (!activeBubbleGame || activeBubbleGame.canvas !== canvas) {
      stopBubbleGame();
      mpBubbleWord = me.currentWord || "BUBBLE";
      activeBubbleGame = new window.BubbleHopGame(canvas, {
        onPop: ({ bonus }) => {
          sendAction({ type: "bubble_pop", bonus });
        },
        onBurst: () => {
          sendAction({ type: "bubble_burst" });
        },
        onUpdate: (info) => {
          if (mobileInput && mobileInput.value.toUpperCase() !== info.typed) {
            mobileInput.value = info.typed;
          }
        },
      }, null, { bubbleColorMode: room.settings?.bubbleColorMode || "classic" });
      activeBubbleGame.startWithWord(mpBubbleWord, me.bubbleDuration || 8);

      mobileInput?.addEventListener("input", () => {
        if (!activeBubbleGame || !activeBubbleGame.running) {
          mobileInput.value = "";
          return;
        }
        const val = mobileInput.value.toUpperCase().replace(/[^A-Z]/g, "");
        if (val.length > activeBubbleGame.typed.length) {
          activeBubbleGame.handleChar(val[val.length - 1]);
        } else if (val.length < activeBubbleGame.typed.length) {
          activeBubbleGame.handleBackspace();
        }
        mobileInput.value = activeBubbleGame.typed;
      });
      mobileInput?.focus();

      bubbleKeyHandler = (e) => {
        if (!state.room || state.room.template !== "bubble-pop" || !activeBubbleGame) return;
        if (e.target && e.target.id === "bh-mp-input") return;
        if (e.key === "Backspace") activeBubbleGame.handleBackspace();
        else if (/^[a-zA-Z]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
          activeBubbleGame.handleChar(e.key);
        }
      };
      window.addEventListener("keydown", bubbleKeyHandler);
    } else if (me.currentWord && me.currentWord !== mpBubbleWord) {
      mpBubbleWord = me.currentWord;
      activeBubbleGame.setTargetWord(me.currentWord, me.bubbleDuration || 8);
    }
  }

  function renderFlagHtml(prompt, compact = false) {
    const flagCode = prompt?.flagCode || "";
    const flagEmoji = prompt?.flagEmoji || "";
    if (!flagCode && !flagEmoji) return "";
    const cls = compact ? "flag-display flag-display-sm" : "flag-display";
    if (flagCode) {
      return `<div class="${cls}"><img src="https://flagcdn.com/w640/${esc(flagCode)}.png" alt="Flag" loading="eager" onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='inline-block';" /><span class="flag-emoji-fallback" style="display:none;">${esc(flagEmoji)}</span></div>`;
    }
    return `<div class="${cls}"><span class="flag-emoji-fallback">${esc(flagEmoji)}</span></div>`;
  }

  function renderWriting(room) {
    if (room.template === "bubble-pop") {
      return renderBubbleMultiplayer(room);
    }
    const me = getMe();
    const lockedCount = room.players.filter((p) => p.locked).length;
    const totalCount = room.players.length;
    const showControls = room.isHost || !me;
    const template = room.template || "blank-slate";

    let promptHtml = "";
    let inputHtml = "";

    if (template === "blank-slate") {
      promptHtml = renderCueCard(room.currentPrompt, me ? (me.locked ? me.answer : state.draftAnswer) : "");
      if (me) {
        inputHtml = me.locked
          ? `<div class="locked-card"><div class="pill pill-round">Locked In ✓</div><div class="locked-word">${esc(me.answer)}</div><button id="btn-unlock-answer" class="btn btn-ghost btn-sm">Edit Word</button></div>`
          : `<form id="answer-form" class="answer-box"><input id="answer-input" class="dry-erase-input" type="text" maxlength="32" placeholder="Type one word..." value="${esc(state.draftAnswer)}" spellcheck="true" autocorrect="on" autocapitalize="words" /><button type="submit" class="btn btn-teal btn-lg">Lock In Answer</button></form>`;
      }
    } else if (template === "prompt-vote") {
      promptHtml = `<div class="cue-card"><div class="cue-card-eyebrow">${esc(room.gameTitle)}</div><div style="font-family:var(--font-display); font-size:clamp(1.7rem,4vw,2.6rem); font-weight:900;">${esc(room.currentPrompt?.text || "")}</div></div>`;
      if (me) {
        inputHtml = me.locked
          ? `<div class="locked-card"><div class="pill pill-round">Submitted ✓</div><div style="font-size:1.25rem; font-weight:800;">"${esc(me.answer)}"</div><button id="btn-unlock-answer" class="btn btn-ghost btn-sm">Edit</button></div>`
          : `<form id="answer-form" class="answer-box"><input id="answer-input" class="dry-erase-input" style="text-transform:none; font-size:1.3rem;" type="text" maxlength="90" placeholder="Write your funniest answer..." value="${esc(state.draftAnswer)}" autocomplete="off" /><button type="submit" class="btn btn-teal btn-lg">Submit Answer</button></form>`;
      }
    } else if (template === "starshot") {
      const pr = room.currentPrompt || {};
      promptHtml = `
        <div class="ss-prompt-card">
          <div class="ss-prompt-meta">
            <span class="ss-cat-pill">🌠 ${esc(pr.category || "Shooting Stars")}</span>
            <span class="ss-spell-note">✨ Auto Spell-Check On</span>
            ${room.settings?.liveValidation !== false ? `<span class="ss-live-note">🛰️ Live Fact-Check On</span>` : ""}
          </div>
          <h2 class="ss-prompt-title">${esc(pr.text || "")}</h2>
          ${pr.hint ? `<p class="ss-prompt-hint">${esc(pr.hint)}</p>` : ""}
          <div class="ss-tier-strip" aria-label="Space launch altitude tiers">
            <span class="ss-tier-chip tier-liftoff">Liftoff <strong>+10</strong></span>
            <span class="ss-tier-chip tier-stratosphere">Stratosphere <strong>+15</strong></span>
            <span class="ss-tier-chip tier-low_orbit">Low Orbit <strong>+30</strong></span>
            <span class="ss-tier-chip tier-lunar">Lunar <strong>+60</strong></span>
            <span class="ss-tier-chip tier-interplanetary">Interplanetary <strong>+85</strong></span>
            <span class="ss-tier-chip tier-supernova">Supernova! <strong>+100</strong></span>
          </div>
        </div>
      `;
      if (me) {
        inputHtml = me.locked
          ? `<div class="locked-card ss-locked-card"><div class="pill pill-round">Rocket Fueled ✓</div><div class="locked-word">${esc(me.answer)}</div><p style="margin:0; font-size:0.84rem; color:var(--text-muted);">Waiting for every astronaut to lock in for liftoff…</p><button id="btn-unlock-answer" class="btn btn-ghost btn-sm">Change Answer</button></div>`
          : `<form id="answer-form" class="answer-box"><input id="answer-input" class="dry-erase-input" style="text-transform:none; font-size:1.35rem;" type="text" maxlength="48" placeholder="Type your most obscure valid answer..." value="${esc(state.draftAnswer)}" autocomplete="off" /><button type="submit" class="btn btn-teal btn-lg">🚀 Lock In Launch</button></form>`;
      }
    } else if (template === "trivia") {
      const flagHtml = renderFlagHtml(room.currentPrompt, false);
      const activeTeam = room.activeTurnTeam || "";
      const activeMeta = TEAM_META[activeTeam];
      const s = room.settings || {};
      const isLightning = Boolean(s.lightningMode);
      const lStats = room.lightningTurnStats;
      const lLog = Array.isArray(room.lightningLog) ? room.lightningLog : [];
      const turnBanner =
        (s.alternatingTurns || isLightning) && activeMeta
          ? `<div style="display:flex;flex-direction:column;align-items:center;gap:6px;margin-bottom:8px;">
               <span style="padding:6px 14px;border-radius:999px;font-weight:800;font-size:0.82rem;letter-spacing:0.04em;background:${activeMeta.pillBg};color:${activeMeta.ink};border:1.5px solid ${activeMeta.border};">
                 ${activeMeta.icon} ${activeMeta.label.toUpperCase()} TEAM'S ${isLightning ? "LIGHTNING " : ""}TURN
               </span>
               ${
                 isLightning && lStats
                   ? `<div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center;font-size:0.82rem;font-weight:700;color:var(--ink-soft);">
                        <span>✓ ${lStats.correct} right</span>
                        <span>• ${lStats.answered} answered</span>
                        <span>• +${lStats.points} pts</span>
                        ${lStats.streak >= 2 ? `<span style="color:#d97706;">• 🔥 ${lStats.streak} streak</span>` : ""}
                      </div>`
                   : ""
               }
             </div>`
          : "";
      const lastFeedback =
        isLightning && lLog.length
          ? `<div style="text-align:center;padding:6px 12px;margin-bottom:8px;border-radius:10px;font-size:0.82rem;font-weight:700;background:${lLog[0].correct ? "#ecfdf5" : "#fff1f2"};color:${lLog[0].correct ? "#047857" : "#be123c"};border:1px solid ${lLog[0].correct ? "#6ee7b7" : "#fda4af"};">
               ${lLog[0].correct ? `✓ Correct! +${lLog[0].points} pts${lLog[0].streakBonus ? " 🔥 Streak!" : ""}` : `✗ Missed! Answer was: ${esc(lLog[0].rightAnswer || "")}`}
             </div>`
          : "";
      promptHtml = `${turnBanner}${lastFeedback}${renderHostAudioCard(room, false)}<div class="cue-card cue-card-flag"><div class="cue-card-eyebrow">${esc(room.gameTitle)}</div>${flagHtml}<div style="font-family:var(--font-display); font-size:clamp(1.25rem,3.2vw,2.1rem); font-weight:900;">${esc(room.currentPrompt?.text || "")}</div></div>`;
      const options = room.currentPrompt?.options || [];
      const isWrongTurn = Boolean(me && (s.alternatingTurns || isLightning) && activeTeam && me.team !== activeTeam);
      const isNotScribe = Boolean(me && s.scribeMode && me.teamRole !== "scribe");
      const teamScribe = me && s.scribeMode
        ? room.players.find((p) => p.team === me.team && p.teamRole === "scribe")
        : null;
      if (me && !isWrongTurn && !isNotScribe) {
        inputHtml = `<div class="trivia-options">${options
          .map(
            (opt, idx) => `
            <button class="trivia-btn ${!isLightning && String(me.answer) === String(idx) ? "chosen" : ""}" data-trivia-idx="${idx}">
              <span class="trivia-letter">${"ABCD"[idx]}</span>
              <span>${esc(opt)}</span>
            </button>
          `
          )
          .join("")}</div>`;
      } else {
        const waitMsg = isWrongTurn
          ? `Waiting for ${activeMeta ? activeMeta.label : "active"} Team's ${isLightning ? "lightning " : ""}turn...`
          : isNotScribe
          ? `Discuss with your team! Your Scribe (${teamScribe ? esc(teamScribe.name) : "assigned scribe"}) locks in the answer.`
          : "";
        inputHtml = `${
          waitMsg
            ? `<div style="text-align:center;padding:10px 14px;margin-bottom:8px;border-radius:12px;background:#f8fafc;border:1px solid #e2e8f0;color:#475569;font-size:0.88rem;font-weight:600;">${waitMsg}</div>`
            : ""
        }<div class="trivia-options">${options
          .map((opt, idx) => `<div class="trivia-btn" style="cursor:default;opacity:0.85;"><span class="trivia-letter">${"ABCD"[idx]}</span><span>${esc(opt)}</span></div>`)
          .join("")}</div>`;
      }
    }

    const isLargeParty = (room.players || []).length > 12;
    const hostControlsHtml = showControls
      ? `<div class="host-controls${isLargeParty ? " host-controls-sticky" : ""}">
          <button id="btn-skip-prompt" class="btn btn-ghost">↻ Skip Card</button>
          <button id="btn-reveal-now" class="btn btn-gold">${template === "prompt-vote" ? "Start Voting" : room.settings?.lightningMode ? "End Team Turn →" : "Reveal Answers Now"}</button>
        </div>`
      : "";

    return `
      <section class="stage-stack">
        ${room.teamScores ? renderTeamScoreBanner(room) : ""}
        ${
          room.roundEndsAt
            ? `<div class="timer-wrap"><div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div><div id="timer-num" class="timer-num">${room.settings.timerSeconds}s</div></div>`
            : ""
        }
        ${promptHtml}
        ${inputHtml}
        <div class="status-strip">
          <div class="status-header"><span>LOCKED IN</span><span>${lockedCount} / ${totalCount}</span></div>
          <div class="player-grid">
            ${room.players
              .map(
                (p) => `
              <div class="player-chip ${p.locked ? "locked" : ""} ${p.connected ? "" : "disconnected"}">
                <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                <div class="player-meta">
                  <div class="player-name">${esc(p.name)}</div>
                  <div class="player-sub">${p.locked ? "Locked in ✓" : "Thinking..."}</div>
                </div>
              </div>
            `
              )
              .join("")}
          </div>
        </div>
        ${hostControlsHtml}
      </section>
    `;
  }

  function renderVoting(room) {
    const me = getMe();
    const votedCount = room.players.filter((p) => p.voted).length;
    const myVoted = Boolean(me?.voted);
    return `
      <section class="stage-stack">
        ${
          room.roundEndsAt
            ? `<div class="timer-wrap"><div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div><div id="timer-num" class="timer-num">30s</div></div>`
            : ""
        }
        <div class="reveal-banner">
          <h2>Vote for your favorite!</h2>
          <p>${esc(room.currentPrompt?.text || "")} • ${votedCount}/${room.players.length} voted</p>
          ${myVoted ? `<div class="vote-status" role="status">Vote locked in ✓ — waiting for remaining players</div>` : ""}
        </div>
        <div class="vote-grid">
          ${(room.voteEntries || [])
            .map((e) => {
              const mine = e.isMine;
              const votedByMe = Boolean(e.votedByMe);
              return `
                <button class="vote-card ${votedByMe ? "voted" : ""}" data-vote-id="${esc(e.id)}" aria-pressed="${votedByMe ? "true" : "false"}" ${!me || mine ? "disabled" : ""}>
                  <div>"${esc(e.text)}"</div>
                  ${votedByMe ? `<div class="vote-badge">✓ Your Vote</div>` : ""}
                  ${mine ? `<div class="vote-own-note">(Your answer)</div>` : ""}
                </button>
              `;
            })
            .join("")}
        </div>
        ${
          room.isHost || !me
            ? `<div class="host-controls"><button id="btn-reveal-now" class="btn btn-gold">Finish Voting &amp; Score →</button></div>`
            : ""
        }
      </section>
    `;
  }

  const STARSHOT_TIER_META = {
    supernova: { icon: "🌟", label: "Supernova!", pts: 100 },
    interplanetary: { icon: "🪐", label: "Interplanetary", pts: 85 },
    lunar: { icon: "🌙", label: "Lunar Orbit", pts: 60 },
    low_orbit: { icon: "🛰️", label: "Low Orbit", pts: 30 },
    stratosphere: { icon: "✈️", label: "Stratosphere Trap", pts: 15 },
    liftoff: { icon: "☁️", label: "Liftoff", pts: 10 },
    scrubbed: { icon: "💨", label: "Launch Scrubbed", pts: 0 },
  };

  function renderStarshotResultCards(room) {
    const results = room.starshotResults || [];
    const maxAlt = Math.max(0, ...results.map((r) => Number(r.altitude || 0)));
    const tierOrder = ["supernova", "interplanetary", "lunar", "low_orbit", "stratosphere", "liftoff", "scrubbed"];

    return results
      .map((r) => {
        const meta = STARSHOT_TIER_META[r.tier] || STARSHOT_TIER_META.scrubbed;
        const isValidating = Boolean(r.validating);
        const isFarthest = !isValidating && maxAlt > 0 && Number(r.altitude || 0) === maxAlt;
        const displayAns = r.matched
          ? r.canonical || r.rawAnswer
          : r.rawAnswer || "(No answer)";
        const spellHtml = r.spellCorrected
          ? `<div class="ss-spell-pill">✨ Spell-corrected from "${esc(r.rawAnswer)}"</div>`
          : "";
        const liveBadgeHtml = isValidating
          ? `<span class="ss-validating-pill">🛰️ Verifying accuracy…</span>`
          : r.liveVerified
          ? `<span class="ss-live-verified-pill">🛰️ Live Verified</span>`
          : "";
        const reasonHtml =
          !isValidating && r.validationReason
            ? `<div class="ss-reason-line">${esc(r.validationReason)}</div>`
            : "";
        const sharedHtml =
          r.matched && Number(r.sharedCount || 1) > 1
            ? `<span class="ss-shared-pill">👯 Same Orbit (${r.sharedCount})</span>`
            : "";
        const overrideHtml = room.isHost
          ? `<div class="ss-override-wrap">
               <span>Judge:</span>
               <select class="ss-override-select" data-ss-override="${esc(r.playerId)}">
                 ${tierOrder
                   .map((tid) => {
                     const m = STARSHOT_TIER_META[tid];
                     return `<option value="${tid}" ${r.tier === tid ? "selected" : ""}>${m.icon} ${m.label} (+${m.pts})</option>`;
                   })
                   .join("")}
               </select>
               ${
                 !r.matched && !isValidating && r.rawAnswer
                   ? `<button type="button" class="btn btn-ghost btn-sm ss-reval-btn" data-ss-revalidate="${esc(r.playerId)}" title="Run live fact-check">🛰️ Verify</button>`
                   : ""
               }
             </div>`
          : "";
        return `
          <div class="ss-result-card tier-${esc(isValidating ? "lunar" : r.tier)} ${isFarthest ? "is-farthest" : ""} ${isValidating ? "is-validating" : ""}">
            <div class="ss-res-head">
              <div class="ss-res-player">
                <div class="avatar-dot" style="background:${esc(r.playerColor)}">${esc(initials(r.playerName))}</div>
                <div>
                  <div class="ss-res-name">${isFarthest ? "👑 " : ""}${esc(r.playerName)}</div>
                  <div class="ss-res-zone">${isValidating ? "Scanning live…" : `${esc(r.zone || "Launchpad")} · ${Number(r.altitude || 0).toLocaleString()} km`}</div>
                </div>
              </div>
              <div class="ss-res-score">
                ${
                  isValidating
                    ? `<span class="ss-validating-pill">📡 Checking…</span>`
                    : `<span class="ss-tier-pill tier-${esc(r.tier)}">${meta.icon} ${esc(r.tierLabel || meta.label)}</span>`
                }
                <strong>${isValidating ? "…" : `+${Number(r.points || 0)} pts`}</strong>
              </div>
            </div>
            <div class="ss-res-answer">
              <span class="ss-ans-main">${esc(displayAns)}</span>
              ${liveBadgeHtml}
              ${sharedHtml}
              ${r.overridden ? `<span class="ss-shared-pill">⚖️ Host Ruling</span>` : ""}
            </div>
            ${spellHtml}
            ${reasonHtml}
            ${overrideHtml}
          </div>
        `;
      })
      .join("");
  }

  function renderStarshotReveal(room) {
    const pr = room.currentPrompt || {};
    return `
      <section class="stage-stack ss-reveal-stage">
        <div class="ss-reveal-header">
          <div>
            <div class="ss-prompt-meta" style="margin-bottom:4px;">
              <span class="ss-cat-pill">🌠 ${esc(pr.category || "Shooting Stars")}</span>
              <span class="pill pill-code">Launch #${room.round} Reveal</span>
            </div>
            <h2 class="ss-reveal-question">${esc(pr.text || "")}</h2>
          </div>
          <div class="ss-reveal-actions">
            <button id="btn-ss-replay" class="btn btn-ghost btn-sm" type="button">↻ Replay Launch</button>
          </div>
        </div>

        <div class="ss-launch-stage">
          <canvas id="starshot-canvas" class="ss-launch-canvas"></canvas>
        </div>

        <div id="ss-results-list" class="ss-results-grid">
          ${renderStarshotResultCards(room)}
        </div>

        <div class="host-controls">
          ${
            room.isHost
              ? (() => {
                  const pendingCnt = (room.starshotResults || []).filter((r) => r.validating).length;
                  return `<button id="btn-lock-scores" class="btn btn-gold btn-lg">${
                    pendingCnt > 0
                      ? `🛰️ Verifying ${pendingCnt}… (Award Now →)`
                      : "Award Launch Points →"
                  }</button>`;
                })()
              : `<span class="pill pill-round">Waiting for host to award points…</span>`
          }
        </div>
      </section>
    `;
  }

  function renderReveal(room) {
    if (room.template === "starshot") {
      return renderStarshotReveal(room);
    }
    const playerMap = Object.fromEntries(room.players.map((p) => [p.id, p]));
    const template = room.template || "blank-slate";
    const canEditGroups = room.isHost && template === "blank-slate";
    const selectedGroup = canEditGroups && state.selectedGroupId
      ? (room.groups || []).find((g) => g.id === state.selectedGroupId) || null
      : null;
    if (state.selectedGroupId && !selectedGroup) {
      state.selectedGroupId = null;
    }
    const mergeBannerHtml = selectedGroup
      ? `<div class="merge-banner" role="status" aria-live="polite">
          <span>Merging <strong>&ldquo;${esc(selectedGroup.label)}&rdquo;</strong> — tap another card to combine, or tap again to cancel</span>
          <button type="button" id="btn-cancel-merge" class="btn btn-ghost btn-sm">Cancel</button>
        </div>`
      : "";

    return `
      <section class="stage-stack">
        <div class="reveal-banner">
          ${template === "trivia" ? renderFlagHtml(room.currentPrompt, true) : ""}
          ${template === "trivia" ? renderHostAudioCard(room, true) : ""}
          <div class="pill pill-code" style="margin-bottom:8px;">${esc(room.currentPrompt?.text || "")}</div>
          <h2>Time to Reveal!</h2>
          <p>${canEditGroups ? "Auto spell-check is on. Tap two cards to merge similar words, or ✕ to split, then award points." : "Let's see how everyone answered!"}</p>
        </div>
        ${mergeBannerHtml}
        <div class="groups-grid">
          ${room.groups
            .map((g, i) => {
              const count = g.playerIds.length;
              const isTrivia = template === "trivia";
              const cls = isTrivia
                ? g.isCorrect
                  ? "pair"
                  : "unique"
                : count === 2
                ? "pair"
                : count >= 3
                ? "crowd"
                : "unique";
              const badge = isTrivia
                ? g.isCorrect
                  ? `✓ CORRECT (+${g.points || 2})`
                  : "✗ 0 PTS"
                : count === 2
                ? "★ +3 GREAT MINDS!"
                : count >= 3
                ? `+1 CROWD (${count})`
                : "0 UNIQUE";
              const selected = state.selectedGroupId === g.id;
              const isMergeTarget = Boolean(selectedGroup) && !selected;
              const corrections = !isTrivia && g.corrections && typeof g.corrections === "object" ? g.corrections : {};
              const corrEntries = Object.entries(corrections);
              const spellNoteHtml =
                !isTrivia && g.spellFixed && corrEntries.length > 0
                  ? count === 1
                    ? `<div class="group-spell-note">✨ Fixed from "${esc(corrEntries[0][1])}"</div>`
                    : `<div class="group-spell-note">✨ Auto spell-matched</div>`
                  : "";
              return `
                <div class="group-card ${cls} ${canEditGroups ? "interactive" : ""} ${selected ? "selected" : ""} ${isMergeTarget ? "merge-target" : ""}" style="animation-delay:${i * 70}ms" data-group-id="${esc(g.id)}">
                  <span class="group-points-badge">${badge}</span>
                  <div class="group-word">${esc(g.label)}</div>
                  ${isMergeTarget ? `<div class="merge-target-hint">Tap to combine with &ldquo;${esc(selectedGroup.label)}&rdquo;</div>` : ""}
                  ${spellNoteHtml}
                  <div class="group-players">
                    ${g.playerIds
                      .map((pid) => {
                        const p = playerMap[pid];
                        if (!p) return "";
                        const origWord = corrections[pid];
                        const origHtml = origWord && count > 1 ? `<span class="chip-orig">("${esc(origWord)}")</span>` : "";
                        return `<span class="mini-chip"><span class="mini-dot" style="background:${esc(p.color)}"></span><span>${esc(p.name)}</span>${origHtml}${room.teamScores ? renderTeamBadge(p.team) : ""}${
                          canEditGroups && count > 1
                            ? `<button class="split-btn" data-split-group="${esc(g.id)}" data-split-player="${esc(pid)}">✕</button>`
                            : ""
                        }</span>`;
                      })
                      .join("")}
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
        <div class="host-controls">
          ${room.isHost ? `<button id="btn-lock-scores" class="btn btn-gold btn-lg">Award Points →</button>` : `<span class="pill pill-round">Waiting for host...</span>`}
        </div>
      </section>
    `;
  }

  window.addEventListener("keydown", (e) => {
    if (!state.room || !state.room.isHost) return;
    const modalOpen =
      !document.getElementById("rules-modal")?.classList.contains("hidden") ||
      !document.getElementById("rename-modal")?.classList.contains("hidden") ||
      window.ChaiFeedback?.isDrawerOpen?.();
    if (modalOpen) return;

    if (e.key === "Escape" && state.room.phase === "reveal" && state.selectedGroupId) {
      e.preventDefault();
      state.selectedGroupId = null;
      render();
      return;
    }

    if (e.key === "Enter" && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey) {
      const tag = (document.activeElement?.tagName || "").toUpperCase();
      if (["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(tag) || document.activeElement?.isContentEditable) {
        return;
      }
      if (state.room.phase === "reveal" && !state.selectedGroupId) {
        document.getElementById("btn-lock-scores")?.click();
      } else if (state.room.phase === "scored") {
        document.getElementById("btn-next-round")?.click();
      }
    }
  });

  function renderScored(room) {
    const isLightning = room.template === "trivia" && Boolean(room.settings?.lightningMode);
    let badgeText = `Round ${room.round} Complete`;
    let nextBtnText = "Next Round →";
    let turnSummaryHtml = "";
    if (isLightning) {
      const activeTeams =
        room.lightningActiveTeams && room.lightningActiveTeams.length
          ? room.lightningActiveTeams
          : getTriviaTeamIds(room);
      const rpt = Math.max(1, Math.min(5, Number(room.settings?.roundsPerTeam || 2)));
      const totalTurns = Math.max(1, activeTeams.length * rpt);
      const activeMeta = TEAM_META[room.activeTurnTeam];
      const nextTeam = activeTeams[room.round % Math.max(1, activeTeams.length)];
      const nextMeta = TEAM_META[nextTeam];
      badgeText = `${activeMeta ? `${activeMeta.icon} ${activeMeta.label} Team Turn Complete` : "Turn Complete"} • Turn ${room.round} of ${totalTurns}`;
      nextBtnText = nextMeta ? `Start ${nextMeta.icon} ${nextMeta.label} Team's Turn →` : "Next Team Turn →";
      const lStats = room.lightningTurnStats;
      if (lStats) {
        turnSummaryHtml = `<p style="margin:6px 0 0;color:var(--text-muted);font-weight:700;">✓ ${lStats.correct} right • ${lStats.answered} answered • +${lStats.points} pts</p>`;
      }
    }
    return `
      <section class="stage-stack">
        <div class="reveal-banner">
          <div class="pill pill-code" style="margin-bottom:8px;">${esc(badgeText)}</div>
          <h2>Scoreboard</h2>
          ${turnSummaryHtml}
        </div>
        ${renderLeaderboard(room)}
        <div class="host-controls">
          ${room.isHost ? `<button id="btn-next-round" class="btn btn-gold btn-lg">${esc(nextBtnText)}</button>` : `<span class="pill pill-round">Waiting for host...</span>`}
        </div>
      </section>
    `;
  }

  function getWinnerCardSummary(room) {
    const isLightning = room.template === "trivia" && Boolean(room.settings?.lightningMode);
    const isStarshot = room.template === "starshot";
    const players = Array.isArray(room.players) ? [...room.players] : [];
    players.sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0));

    let winnerHeading = "Game Complete!";
    let funStat = "";
    let podium = [];

    if (isLightning) {
      const rpt = Math.max(1, Math.min(5, Number(room.settings?.roundsPerTeam || 2)));
      const winningTeamIds =
        room.winningTeams && room.winningTeams.length
          ? room.winningTeams
          : Array.from(new Set((room.winners || []).map((w) => w.team).filter(Boolean)));
      const teamLabels = winningTeamIds.map((t) => {
        const m = TEAM_META[t];
        return m ? `${m.icon} ${m.label} Team` : `${t} Team`;
      });
      const topScore = room.winners?.[0]?.score ?? 0;
      winnerHeading =
        teamLabels.length > 1
          ? `${teamLabels.join(" & ")} Tie!`
          : teamLabels.length === 1
          ? `${teamLabels[0]} Wins!`
          : "Game Complete!";
      const memberNames = (room.winners || []).map((w) => w.name).join(", ");
      funStat = `Most points (${topScore} pts) after ${rpt} ${rpt === 1 ? "round" : "rounds"} per team${memberNames ? ` • ${memberNames}` : ""}`;

      if (room.teamScores && typeof room.teamScores === "object") {
        podium = Object.entries(room.teamScores)
          .map(([teamKey, score]) => {
            const m = TEAM_META[teamKey];
            return {
              name: m ? `${m.label} Team` : `${teamKey} Team`,
              score: Number(score) || 0,
              color: m?.color || "#f59e0b",
            };
          })
          .sort((a, b) => b.score - a.score)
          .slice(0, 3);
      }
    } else {
      const winners = Array.isArray(room.winners) && room.winners.length ? room.winners : players.slice(0, 1);
      const names = winners.map((w) => w.name).filter(Boolean).join(" & ") || "Champion";
      winnerHeading = `${names} ${winners.length > 1 ? "Win!" : "Wins!"}`;
      const topScore = winners[0]?.score ?? room.settings?.targetScore ?? 0;
      const rounds = Number(room.round || 1);
      funStat = `Reached ${topScore} points${
        isStarshot ? ` (${(topScore * 10).toLocaleString()} km altitude)` : ""
      } in ${rounds} ${rounds === 1 ? "round" : "rounds"}!`;
    }

    if (!podium.length) {
      podium = players.slice(0, 3).map((p) => ({
        name: p.name || "Player",
        score: Number(p.score) || 0,
        color: p.color || "#818cf8",
      }));
    }

    const roundStatLine = isLightning
      ? `⚡ Team Blitz • ${players.length} ${players.length === 1 ? "player" : "players"}`
      : isStarshot
      ? `🚀 ${Number(room.round || 1)} ${Number(room.round || 1) === 1 ? "round" : "rounds"} • ${players.length} ${players.length === 1 ? "player" : "players"} • ${((podium[0]?.score || 0) * 10).toLocaleString()} km`
      : `🏆 ${Number(room.round || 1)} ${Number(room.round || 1) === 1 ? "round" : "rounds"} • ${players.length} ${players.length === 1 ? "player" : "players"}`;

    return {
      gameTitle: room.gameTitle || "Chilling with Chai",
      winnerHeading,
      funStat,
      roundStatLine,
      podium,
      isStarshot,
    };
  }

  function buildWinnerRecapText(room) {
    const info = getWinnerCardSummary(room);
    const medals = ["🥇", "🥈", "🥉"];
    const maxScore = Math.max(1, info.podium[0]?.score || 1);
    const barColors = ["🟨", "🟧", "🟪"];
    const podiumLines = info.podium.map((entry, idx) => {
      const blocks = Math.max(1, Math.min(5, Math.round((entry.score / maxScore) * 5)));
      const bar = barColors[idx].repeat(blocks) + "⬛".repeat(5 - blocks);
      const scoreText = info.isStarshot
        ? `${entry.score} pts (${(entry.score * 10).toLocaleString()} km)`
        : `${entry.score} pts`;
      return `${medals[idx]} ${entry.name} ${bar} ${scoreText}`;
    });
    const baseUrl = (state.serverInfo && state.serverInfo.baseUrl) || "https://chillinwithchai.fun";
    return [
      `☕ Chilling with Chai — ${info.gameTitle}`,
      `👑 ${info.winnerHeading}`,
      info.roundStatLine,
      ...podiumLines,
      `Play free (no app): ${baseUrl}`,
    ].join("\n");
  }

  function drawRoundedRectPath(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function fitCanvasText(ctx, text, maxWidth) {
    const raw = String(text || "");
    if (ctx.measureText(raw).width <= maxWidth) return raw;
    let out = raw;
    while (out.length > 1 && ctx.measureText(out + "…").width > maxWidth) {
      out = out.slice(0, -1);
    }
    return out + "…";
  }

  function drawWinnerCardCanvas(canvas, room) {
    if (!canvas || typeof canvas.getContext !== "function") return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = 1200;
    const H = 630;
    canvas.width = W;
    canvas.height = H;

    const info = getWinnerCardSummary(room);

    // Rich dark celebration gradient background
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#0f172a");
    bg.addColorStop(0.55, "#1e1b4b");
    bg.addColorStop(1, "#312e81");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Warm golden ambient glow behind crown/podium
    const glow = ctx.createRadialGradient(W / 2, 165, 20, W / 2, 165, 420);
    glow.addColorStop(0, "rgba(245, 158, 11, 0.28)");
    glow.addColorStop(1, "rgba(245, 158, 11, 0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, W, H);

    // Subtle deterministic confetti accents
    const confettiColors = ["#fbbf24", "#34d399", "#818cf8", "#fb7185", "#38bdf8"];
    const dots = [
      [96, 115, 7], [175, 78, 5], [260, 148, 6], [1040, 108, 7], [1110, 175, 5],
      [955, 84, 6], [128, 495, 6], [1072, 480, 7], [84, 310, 5], [1124, 330, 6],
    ];
    dots.forEach(([x, y, r], i) => {
      ctx.fillStyle = confettiColors[i % confettiColors.length];
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;

    // Outer frame border
    drawRoundedRectPath(ctx, 24, 24, W - 48, H - 48, 28);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Top bar: brand pill + game badge
    ctx.textBaseline = "middle";
    ctx.font = '700 22px "Inter", system-ui, -apple-system, sans-serif';
    ctx.fillStyle = "#fde68a";
    ctx.textAlign = "left";
    ctx.fillText("☕ CHILLING WITH CHAI", 64, 72);

    ctx.font = '700 20px "Inter", system-ui, -apple-system, sans-serif';
    const gameLabel = fitCanvasText(ctx, info.gameTitle.toUpperCase(), 420);
    const pillW = Math.min(460, ctx.measureText(gameLabel).width + 44);
    drawRoundedRectPath(ctx, W - 64 - pillW, 50, pillW, 44, 22);
    ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
    ctx.fill();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.fillStyle = "#f8fafc";
    ctx.textAlign = "center";
    ctx.fillText(gameLabel, W - 64 - pillW / 2, 72);

    // Crown & Winner Title
    ctx.font = '48px "Apple Color Emoji", "Segoe UI Emoji", sans-serif';
    ctx.textAlign = "center";
    ctx.fillText("👑", W / 2, 138);

    ctx.font = '800 50px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
    ctx.fillStyle = "#ffffff";
    ctx.fillText(fitCanvasText(ctx, info.winnerHeading, W - 160), W / 2, 202);

    ctx.font = '600 23px "Inter", system-ui, sans-serif';
    ctx.fillStyle = "#cbd5e1";
    ctx.fillText(fitCanvasText(ctx, info.roundStatLine, W - 160), W / 2, 248);

    // Top-3 Podium Columns (2nd | 1st | 3rd)
    const podiumSlots = [
      { rankIdx: 1, medal: "🥈", x: 140, w: 280, h: 185, accent: "#cbd5e1", bg: "rgba(255, 255, 255, 0.08)" },
      { rankIdx: 0, medal: "🥇", x: 445, w: 310, h: 225, accent: "#fbbf24", bg: "rgba(245, 158, 11, 0.18)" },
      { rankIdx: 2, medal: "🥉", x: 780, w: 280, h: 165, accent: "#f59e0b", bg: "rgba(255, 255, 255, 0.06)" },
    ];
    const baseY = 534;

    podiumSlots.forEach((slot) => {
      const entry = info.podium[slot.rankIdx];
      if (!entry) return;
      const topY = baseY - slot.h;
      drawRoundedRectPath(ctx, slot.x, topY, slot.w, slot.h, 20);
      ctx.fillStyle = slot.bg;
      ctx.fill();
      ctx.strokeStyle = slot.rankIdx === 0 ? "rgba(251, 191, 36, 0.65)" : "rgba(255, 255, 255, 0.16)";
      ctx.lineWidth = slot.rankIdx === 0 ? 3 : 1.5;
      ctx.stroke();

      const cx = slot.x + slot.w / 2;
      ctx.textAlign = "center";
      ctx.font = '38px "Apple Color Emoji", "Segoe UI Emoji", sans-serif';
      ctx.fillText(slot.medal, cx, topY + 42);

      ctx.font = '700 28px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
      ctx.fillStyle = "#ffffff";
      ctx.fillText(fitCanvasText(ctx, entry.name, slot.w - 32), cx, topY + 96);

      ctx.font = '800 32px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
      ctx.fillStyle = slot.accent;
      ctx.fillText(`${entry.score} pts`, cx, topY + 142);

      if (info.isStarshot && slot.h >= 180) {
        ctx.font = '600 17px "Inter", system-ui, sans-serif';
        ctx.fillStyle = "#e2e8f0";
        ctx.fillText(`${(entry.score * 10).toLocaleString()} km`, cx, topY + 174);
      }
    });

    // Subtle footer badge
    ctx.font = '600 20px "Inter", system-ui, sans-serif';
    ctx.fillStyle = "rgba(226, 232, 240, 0.82)";
    ctx.textAlign = "center";
    ctx.fillText("Play free with friends • chillinwithchai.fun", W / 2, 574);
  }

  function exportWinnerCardBlob(canvas) {
    return new Promise((resolve) => {
      if (!canvas) return resolve(null);
      if (typeof canvas.toBlob === "function") {
        try {
          canvas.toBlob((blob) => resolve(blob || null), "image/png");
          return;
        } catch {}
      }
      resolve(null);
    });
  }

  function renderFinished(room) {
    const info = getWinnerCardSummary(room);
    const recapText = buildWinnerRecapText(room);
    return `
      <section class="stage-stack">
        <div class="victory-card">
          <div class="crown">👑</div>
          <h1 class="winner-title">${esc(info.winnerHeading)}</h1>
          <p style="color:var(--text-muted); margin:0;">${esc(info.funStat)}</p>
        </div>
        <div class="winner-share-card">
          <canvas id="winner-card-canvas" class="winner-card-canvas" width="1200" height="630" aria-label="Shareable winner card for ${esc(info.gameTitle)}"></canvas>
          <pre id="winner-recap-preview" class="winner-recap-preview">${esc(recapText)}</pre>
          <div class="winner-share-actions">
            <button id="btn-share-result" type="button" class="btn btn-gold">📤 Share Result</button>
            <button id="btn-copy-recap" type="button" class="btn btn-teal btn-sm">📋 Copy Recap</button>
            <button id="btn-download-card" type="button" class="btn btn-ghost btn-sm">⬇️ Save Card</button>
          </div>
        </div>
        ${renderLeaderboard(room)}
        <div class="host-controls">
          <button id="btn-replay-confetti" class="btn btn-ghost">🎉 Celebrate</button>
          ${room.isHost ? `<button id="btn-play-again" class="btn btn-gold btn-lg">Play Again</button>` : ""}
        </div>
      </section>
    `;
  }

  function renderCodenamesLobby(room) {
    const me = getMe();
    const joinUrl = buildJoinUrl(room.code);
    const qrSvg = window.renderQRSvg ? window.renderQRSvg(joinUrl, 170) : "";
    const isTelugu = room.gameId === "telugu-codenames" || (room.gameTitle || "").includes("తెలుగు");
    const redPlayers = room.players.filter((p) => p.team === "red");
    const bluePlayers = room.players.filter((p) => p.team === "blue");
    const redSpy = redPlayers.filter((p) => p.cnRole === "spymaster");
    const redOps = redPlayers.filter((p) => p.cnRole !== "spymaster");
    const blueSpy = bluePlayers.filter((p) => p.cnRole === "spymaster");
    const blueOps = bluePlayers.filter((p) => p.cnRole !== "spymaster");
    const hasMinPlayers = room.players.length >= 4;
    const missingRoles = [];
    if (redSpy.length < 1) missingRoles.push("Red Spymaster");
    if (redOps.length < 1) missingRoles.push("Red Operative");
    if (blueSpy.length < 1) missingRoles.push("Blue Spymaster");
    if (blueOps.length < 1) missingRoles.push("Blue Operative");
    const canStart = (hasMinPlayers && missingRoles.length === 0) || room.isPreview;
    const startBlockReason = !hasMinPlayers
      ? `Need at least 4 players (${room.players.length}/4)`
      : missingRoles.length
      ? `Need: ${missingRoles.join(", ")}`
      : "";

    const renderMember = (p) => `
      <div class="player-chip ${p.connected ? "" : "disconnected"}">
        <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
        <div class="player-meta">
          <div class="player-name">${esc(p.name)}${p.id === state.clientId ? " (You)" : ""}</div>
          <div class="player-sub">${p.cnRole === "spymaster" ? "🔑 Spymaster" : "👥 Operative"}</div>
        </div>
        ${
          room.isHost && p.id !== state.clientId
            ? `<button class="kick-btn" data-kick-id="${esc(p.id)}" title="Remove">✕</button>`
            : ""
        }
      </div>
    `;

    return `
      <section class="cn-lobby">
        <div class="cn-lobby-top">
          <div class="panel-card cn-join-card">
            <div class="qr-box">${qrSvg}</div>
            <div class="qr-label">Scan QR or enter code</div>
            <div class="room-code-big">${esc(room.code)}</div>
            ${renderShareLinkBlock(room)}
            <div class="join-hint">Each player should join on their phone so the <strong>Spymaster</strong> gets a private key grid!</div>
          </div>

          <div class="panel-card cn-header-card">
            <div class="cn-brand-row">
              <span class="cn-emoji">${esc(room.gameIcon || "🕵️")}</span>
              <div>
                <h2>${esc(room.gameTitle || "Codenames")}</h2>
                <p>${esc(room.gameTagline || "Two teams, separate Spymaster & Team views!")}</p>
              </div>
            </div>
            <div class="cn-rules-mini">
              <span><strong>${isTelugu ? "Spymaster (క్లూ ఇచ్చేవారు)" : "Spymaster"}</strong> sees the full color key and gives a 1-word clue + count.</span>
              <span><strong>${isTelugu ? "Operatives (జట్టు సభ్యులు)" : "Operatives"}</strong> see clean cards and guess their team's words. Avoid the Assassin ☠️!</span>
              <span><strong>Team setup (min 4 players):</strong> Each team needs at least <strong>1 Spymaster</strong> and <strong>1 Operative</strong> to start.</span>
            </div>
            ${renderHostJoinCta(
              me,
              "Enter your name to play on this device and pick a team below. (Spymasters should use their own phone to keep the key private.)"
            )}
            <div class="cn-lobby-actions">
              ${
                room.isHost
                  ? `<button id="cn-shuffle-btn" class="btn btn-ghost btn-sm">🔀 Shuffle Teams</button>
                     <button id="cn-start-btn" class="btn btn-gold btn-lg" ${canStart ? "" : "disabled"} title="${esc(startBlockReason || "Start Codenames")}">
                       ${canStart ? "Start Game →" : esc(startBlockReason)}
                     </button>`
                  : `<div class="lobby-waiting-status">
                       <span class="join-link-live-dot" aria-hidden="true"></span>
                       <span>${canStart ? "All teams ready — waiting for host to start…" : `${esc(startBlockReason)} — pick your team &amp; role below`}</span>
                     </div>`
              }
            </div>
          </div>
        </div>

        <div class="cn-teams-grid">
          <div class="panel-card cn-team-card cn-team-red">
            <div class="cn-team-head">
              <h3>🔴 Red Team${isTelugu ? ` <span class="cn-te-sub">ఎరుపు జట్టు</span>` : ""}</h3>
              <span class="cn-count-pill">${redPlayers.length}</span>
            </div>
            <div class="cn-role-section">
              <div class="cn-role-label">🔑 Spymaster (Clue-Giver)</div>
              <div class="players-grid">${redSpy.length ? redSpy.map(renderMember).join("") : `<div class="cn-empty-slot">No Spymaster yet</div>`}</div>
            </div>
            <div class="cn-role-section">
              <div class="cn-role-label">👥 Operatives (Guessers)</div>
              <div class="players-grid">${redOps.length ? redOps.map(renderMember).join("") : `<div class="cn-empty-slot">No operatives yet</div>`}</div>
            </div>
            ${
              me
                ? `<div class="cn-role-btns">
                     <button class="btn btn-sm ${me.team === "red" && me.cnRole === "spymaster" ? "btn-red-solid" : "btn-ghost"}" data-cn-team="red" data-cn-role="spymaster">🔑 Be Red Spymaster</button>
                     <button class="btn btn-sm ${me.team === "red" && me.cnRole !== "spymaster" ? "btn-red-solid" : "btn-ghost"}" data-cn-team="red" data-cn-role="operative">👥 Join Red Team</button>
                   </div>`
                : ""
            }
          </div>

          <div class="panel-card cn-team-card cn-team-blue">
            <div class="cn-team-head">
              <h3>🔵 Blue Team${isTelugu ? ` <span class="cn-te-sub">నీలం జట్టు</span>` : ""}</h3>
              <span class="cn-count-pill">${bluePlayers.length}</span>
            </div>
            <div class="cn-role-section">
              <div class="cn-role-label">🔑 Spymaster (Clue-Giver)</div>
              <div class="players-grid">${blueSpy.length ? blueSpy.map(renderMember).join("") : `<div class="cn-empty-slot">No Spymaster yet</div>`}</div>
            </div>
            <div class="cn-role-section">
              <div class="cn-role-label">👥 Operatives (Guessers)</div>
              <div class="players-grid">${blueOps.length ? blueOps.map(renderMember).join("") : `<div class="cn-empty-slot">No operatives yet</div>`}</div>
            </div>
            ${
              me
                ? `<div class="cn-role-btns">
                     <button class="btn btn-sm ${me.team === "blue" && me.cnRole === "spymaster" ? "btn-blue-solid" : "btn-ghost"}" data-cn-team="blue" data-cn-role="spymaster">🔑 Be Blue Spymaster</button>
                     <button class="btn btn-sm ${me.team === "blue" && me.cnRole !== "spymaster" ? "btn-blue-solid" : "btn-ghost"}" data-cn-team="blue" data-cn-role="operative">👥 Join Blue Team</button>
                   </div>`
                : ""
            }
          </div>
        </div>
      </section>
    `;
  }

  const cnPendingGuess = {
    index: null,
    contextKey: "",
    submitting: false,
  };
  let cnDismissListenersBound = false;

  function buildCnContextKey(room) {
    const cn = room && room.codenames;
    if (!room || !cn) return "";
    const revealedSig = (cn.board || []).map((c) => (c.revealed ? "1" : "0")).join("");
    return `${room.code || ""}|${room.phase || ""}|${cn.turn || ""}|${cn.turnPhase || ""}|${revealedSig}`;
  }

  function syncCnPendingGuessUI() {
    document.querySelectorAll(".cn-card[data-cn-idx]").forEach((cardEl) => {
      const idx = parseInt(cardEl.dataset.cnIdx, 10);
      const isClickable = cardEl.classList.contains("cn-clickable");
      const isPending = isClickable && cnPendingGuess.index === idx;
      cardEl.classList.toggle("cn-pending-confirm", isPending);
      if (isClickable) {
        cardEl.setAttribute("aria-pressed", isPending ? "true" : "false");
        const baseLabel = cardEl.dataset.cnBaseLabel || cardEl.getAttribute("aria-label") || "";
        cardEl.setAttribute("aria-label", isPending ? `${baseLabel} — Tap again to reveal` : baseLabel);
      }
    });
  }

  function clearCnPendingGuess() {
    if (cnPendingGuess.index === null) return;
    cnPendingGuess.index = null;
    syncCnPendingGuessUI();
  }

  function ensureCnDismissListeners() {
    if (cnDismissListenersBound) return;
    cnDismissListenersBound = true;
    document.addEventListener("click", (e) => {
      if (cnPendingGuess.index === null) return;
      if (e.target && e.target.closest && e.target.closest(".cn-card.cn-clickable")) return;
      clearCnPendingGuess();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && cnPendingGuess.index !== null) {
        clearCnPendingGuess();
      }
    });
  }

  function renderCodenamesPlay(room) {
    const cn = room.codenames;
    if (!cn) return `<div class="panel-card"><p>Preparing board...</p></div>`;
    const me = getMe();
    const isFinished = room.phase === "finished";
    const canSeeKey = Boolean(cn.viewerCanSeeKey);
    const isSpymaster = Boolean(cn.viewerIsSpymaster);
    const myTeam = cn.viewerTeam || (me ? me.team : "");
    const turn = cn.turn;
    const turnLabel = turn === "red" ? "Red Team" : "Blue Team";
    const isMyTurn = myTeam === turn;
    const canGiveClue = !isFinished && cn.turnPhase === "clue" && ((isMyTurn && isSpymaster) || (room.isPreview && room.isHost));
    const canGuess = !isFinished && cn.turnPhase === "guess" && ((isMyTurn && !isSpymaster) || (room.isHost && !isSpymaster) || (room.isPreview && room.isHost && !isSpymaster));
    const canEndTurn = !isFinished && cn.turnPhase === "guess" && ((isMyTurn && !isSpymaster) || room.isHost);

    const nextContextKey = buildCnContextKey(room);
    if (!canGuess || cnPendingGuess.contextKey !== nextContextKey) {
      cnPendingGuess.index = null;
      cnPendingGuess.contextKey = nextContextKey;
      cnPendingGuess.submitting = false;
    } else if (
      cnPendingGuess.index !== null &&
      !(cn.board || []).some((c) => c.index === cnPendingGuess.index && !c.revealed)
    ) {
      cnPendingGuess.index = null;
    }

    const previewBar = room.isPreview
      ? `<div class="cn-preview-bar">
           <span class="cn-preview-label">🧪 Staging Role Preview:</span>
           <button class="btn btn-sm ${myTeam === "red" && isSpymaster ? "btn-red-solid" : "btn-ghost"}" data-cn-team="red" data-cn-role="spymaster">🔑 Red Spymaster</button>
           <button class="btn btn-sm ${myTeam === "red" && !isSpymaster ? "btn-red-solid" : "btn-ghost"}" data-cn-team="red" data-cn-role="operative">👥 Red Operative</button>
           <button class="btn btn-sm ${myTeam === "blue" && isSpymaster ? "btn-blue-solid" : "btn-ghost"}" data-cn-team="blue" data-cn-role="spymaster">🔑 Blue Spymaster</button>
           <button class="btn btn-sm ${myTeam === "blue" && !isSpymaster ? "btn-blue-solid" : "btn-ghost"}" data-cn-team="blue" data-cn-role="operative">👥 Blue Operative</button>
         </div>`
      : "";

    const isTelugu = room.gameId === "telugu-codenames" || (cn.board || []).some((c) => Boolean(c.telugu));
    const roleBanner = isFinished
      ? `<div class="cn-status-banner cn-banner-win-${esc(cn.winner || "red")}">
           <div>
             <strong>${cn.winner === "red" ? "🔴 Red Team Wins!" : "🔵 Blue Team Wins!"}</strong>
             <span>${cn.winReason === "assassin" ? " — The other team hit the Assassin card ☠️!" : isTelugu ? " — Found all their Telugu words!" : " — Found all their words!"}</span>
           </div>
           <div class="cn-win-btns">
             ${
               room.isHost
                 ? `<button id="cn-new-board" class="btn btn-gold btn-sm">New Board →</button>
                    <button id="cn-back-lobby" class="btn btn-ghost btn-sm">Teams Lobby</button>`
                 : `<span class="pill pill-round">Waiting for host...</span>`
             }
           </div>
         </div>`
      : canSeeKey
      ? `<div class="cn-role-banner cn-banner-spymaster">
           <strong>🔑 SPYMASTER KEY VIEW</strong>
           <span>Full grid visible — keep your screen hidden from your team! (${myTeam === "red" ? "Red Team" : myTeam === "blue" ? "Blue Team" : "Host"})</span>
         </div>`
      : `<div class="cn-role-banner cn-banner-operative">
           <strong>👥 TEAM MEMBER VIEW (${myTeam === "red" ? "Red Team" : myTeam === "blue" ? "Blue Team" : "Spectator"})</strong>
           <span>${cn.turnPhase === "clue" ? `Waiting for ${turnLabel}'s Spymaster clue…` : `${turnLabel}: Tap a card twice to reveal!`}</span>
         </div>`;

    const cluePanel = isFinished
      ? ""
      : canGiveClue
      ? `<form id="cn-clue-form" class="cn-clue-form cn-clue-turn-${esc(turn)}">
           <span class="cn-clue-prompt">${turnLabel} Spymaster Clue:</span>
           <input id="cn-clue-word" class="text-input cn-clue-input" type="text" maxlength="24" placeholder="One-word clue" autocomplete="off" required />
           <select id="cn-clue-count" class="text-input cn-count-select" aria-label="Number of cards">
             <option value="1">1</option>
             <option value="2" selected>2</option>
             <option value="3">3</option>
             <option value="4">4</option>
             <option value="5">5</option>
             <option value="6">6</option>
             <option value="7">7</option>
             <option value="8">8</option>
             <option value="9">9</option>
             <option value="0">∞</option>
           </select>
           <button type="submit" class="btn btn-gold btn-sm">Give Clue →</button>
         </form>`
      : cn.clue
      ? `<div class="cn-active-clue cn-clue-turn-${esc(cn.clue.team)}">
           <span class="cn-active-clue-tag">${cn.clue.team === "red" ? "RED" : "BLUE"} CLUE</span>
           <strong class="cn-active-clue-word">${esc(cn.clue.word)} · ${cn.clue.count === 0 ? "∞" : cn.clue.count}</strong>
           <span class="cn-guesses-pill">${cn.guessesLeft === 99 ? "Unlimited guesses" : `${cn.guessesLeft} guess${cn.guessesLeft === 1 ? "" : "es"} left`}</span>
           ${canEndTurn ? `<button id="cn-end-turn-btn" class="btn btn-ghost btn-sm">End Turn</button>` : ""}
         </div>`
      : `<div class="cn-waiting-bar cn-clue-turn-${esc(turn)}">
           ⏳ Waiting for <strong>${turnLabel} Spymaster</strong> to give a clue…
         </div>`;

    const legend = canSeeKey && !isFinished
      ? `<div class="cn-legend">
           <span class="cn-leg-item cn-leg-red">Red (${cn.redRemaining})</span>
           <span class="cn-leg-item cn-leg-blue">Blue (${cn.blueRemaining})</span>
           <span class="cn-leg-item cn-leg-neutral">Neutral</span>
           <span class="cn-leg-item cn-leg-assassin">☠ Assassin</span>
         </div>`
      : "";

    const hintsList = isSpymaster && !isFinished ? cn.hints || [] : [];
    const hintsLeft = Number.isFinite(cn.hintsLeft) ? cn.hintsLeft : 0;
    const hintsLimit = Number.isFinite(cn.hintsLimit) ? cn.hintsLimit : 2;
    const hintsPanel = isSpymaster && !isFinished
      ? hintsList.length
        ? `<div class="cn-hints-panel">
             <div class="cn-hints-head">
               <strong>💡 Clue Ideas (${hintsLeft}/${hintsLimit} hints left)</strong>
               <span>Tap a suggestion to fill your clue • hover to highlight words</span>
             </div>
             <div class="cn-hints-list">
               ${hintsList
                 .map(
                   (h) => `
                 <button
                   type="button"
                   class="cn-hint-chip cn-hint-${esc(h.risk || "safe")}"
                   data-cn-hint-clue="${esc(h.clue)}"
                   data-cn-hint-count="${h.count}"
                   data-cn-hint-words="${esc((h.words || []).join(","))}"
                   title="${esc(h.clue)} connects: ${esc((h.words || []).join(", "))}${h.avoids?.length ? ` (watch: ${esc(h.avoids.join(", "))})` : ""}"
                 >
                   <div class="cn-hint-top">
                     <span class="cn-hint-word">${esc(h.clue)} · ${h.count}</span>
                     <span class="cn-hint-badge">${h.risk === "safe" ? "SAFE" : "WATCH"}</span>
                   </div>
                   <div class="cn-hint-targets">${esc((h.words || []).join(" • "))}</div>
                   ${h.avoids?.length ? `<div class="cn-hint-avoid">⚠ Watch: ${esc(h.avoids.join(", "))}</div>` : ""}
                 </button>`
                 )
                 .join("")}
             </div>
           </div>`
        : canGiveClue && isMyTurn
        ? `<div class="cn-hint-request-row">
             <button
               type="button"
               id="cn-request-hint-btn"
               class="btn btn-ghost btn-sm cn-hint-request-btn"
               ${hintsLeft > 0 ? "" : "disabled"}
             >
               ${hintsLeft > 0 ? `💡 Stuck? Ask for Clue Hint (${hintsLeft}/${hintsLimit} left)` : `💡 No Clue Hints Left (0/${hintsLimit})`}
             </button>
           </div>`
        : ""
      : "";

    const boardHtml = (cn.board || [])
      .map((card) => {
        const revealed = Boolean(card.revealed);
        const role = card.role || "hidden";
        const stateCls = revealed ? `cn-revealed cn-role-${role}` : canSeeKey ? `cn-key cn-key-${role}` : "cn-hidden";
        const clickable = !revealed && canGuess;
        const isPending = clickable && cnPendingGuess.index === card.index;
        const baseLabel = `${card.word}${revealed ? ` (${role})` : canSeeKey ? ` (${role})` : ""}`;
        const ariaLabel = isPending ? `${baseLabel} — Tap again to reveal` : baseLabel;
        return `
          <button
            type="button"
            class="cn-card ${stateCls} ${clickable ? "cn-clickable" : ""} ${isPending ? "cn-pending-confirm" : ""}"
            data-cn-idx="${card.index}"
            data-cn-base-label="${esc(baseLabel)}"
            ${clickable ? `aria-pressed="${isPending ? "true" : "false"}"` : "disabled"}
            aria-label="${esc(ariaLabel)}"
          >
            ${revealed ? `<span class="cn-card-stamp">${role === "assassin" ? "☠" : "✓"}</span>` : ""}
            ${!revealed && canSeeKey && role === "assassin" ? `<span class="cn-card-badge">☠</span>` : ""}
            <span class="cn-word-en">${esc(card.word)}</span>
            ${card.telugu ? `<span class="cn-word-te">${esc(card.telugu)}</span>` : ""}
            ${clickable ? `<span class="cn-confirm-pill" aria-hidden="true">Tap again to reveal</span>` : ""}
          </button>
        `;
      })
      .join("");

    const logHtml = (cn.log || []).length
      ? `<div class="cn-log">
           ${cn.log
             .slice()
             .reverse()
             .slice(0, 6)
             .map(
               (entry) => `
             <div class="cn-log-item cn-log-${esc(entry.team)}">
               <span class="cn-log-dot"></span>
               <span><strong>${entry.team === "red" ? "RED" : "BLUE"}</strong> ${entry.type === "clue" ? `clue: <em>${esc(entry.text)}</em>` : entry.type === "pass" ? "ended turn" : `picked <strong>${esc(entry.text)}</strong> (${esc(entry.role)})`}</span>
             </div>`
             )
             .join("")}
         </div>`
      : "";

    return `
      <section class="cn-play">
        ${previewBar}
        <div class="cn-scoreboard">
          <div class="cn-score-pill cn-score-red ${turn === "red" && !isFinished ? "active" : ""}">
            <span class="cn-score-dot"></span>
            <span class="cn-score-name">RED</span>
            <span class="cn-score-num">${cn.redRemaining}</span>
          </div>
          <div class="cn-turn-mid">
            ${isFinished ? "GAME OVER" : `${turnLabel.toUpperCase()}'S TURN`}
          </div>
          <div class="cn-score-pill cn-score-blue ${turn === "blue" && !isFinished ? "active" : ""}">
            <span class="cn-score-num">${cn.blueRemaining}</span>
            <span class="cn-score-name">BLUE</span>
            <span class="cn-score-dot"></span>
          </div>
        </div>
        ${roleBanner}
        ${cluePanel}
        ${legend}
        ${hintsPanel}
        <div class="cn-board">${boardHtml}</div>
        ${logHtml}
      </section>
    `;
  }

  function bindCodenamesEvents(room) {
    ensureCnDismissListeners();
    if (room && room.phase === "lobby") {
      cnPendingGuess.index = null;
      cnPendingGuess.contextKey = "";
      cnPendingGuess.submitting = false;
      bindShareLinkEvents(room);
    }
    bindHostJoinForm();
    document.querySelectorAll("[data-kick-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendAction({ type: "kick_player", playerId: btn.dataset.kickId });
      });
    });
    document.querySelectorAll("[data-trivia-team]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const payload = { type: "trivia_set_team", team: btn.dataset.triviaTeam };
        if (btn.dataset.triviaPlayer) payload.playerId = btn.dataset.triviaPlayer;
        sendAction(payload);
      });
    });
    document.getElementById("trivia-shuffle-btn")?.addEventListener("click", () => {
      sendAction({ type: "trivia_randomize_teams" });
    });
    document.querySelectorAll("[data-trivia-scribe]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendAction({ type: "trivia_set_scribe", playerId: btn.dataset.triviaScribe });
      });
    });
    document.querySelectorAll("[data-cn-team]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendAction({
          type: "cn_set_role",
          team: btn.dataset.cnTeam,
          cnRole: btn.dataset.cnRole,
        });
      });
    });
    document.getElementById("cn-shuffle-btn")?.addEventListener("click", () => {
      sendAction({ type: "cn_randomize_teams" });
    });
    document.getElementById("cn-start-btn")?.addEventListener("click", async () => {
      const res = await sendAction({ type: "start_game" });
      if (res?.type === "error") showToast(res.message, true);
    });
    document.getElementById("cn-clue-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const word = (document.getElementById("cn-clue-word")?.value || "").trim();
      const count = parseInt(document.getElementById("cn-clue-count")?.value || "1", 10);
      if (!word) return;
      const res = await sendAction({ type: "cn_give_clue", word, count });
      if (res?.type === "error") showToast(res.message, true);
    });
    document.querySelectorAll(".cn-card.cn-clickable").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (cnPendingGuess.submitting) return;
        const idx = parseInt(btn.dataset.cnIdx, 10);
        if (cnPendingGuess.index !== idx) {
          cnPendingGuess.index = idx;
          syncCnPendingGuessUI();
          return;
        }
        cnPendingGuess.index = null;
        cnPendingGuess.submitting = true;
        syncCnPendingGuessUI();
        try {
          const res = await sendAction({ type: "cn_guess", index: idx });
          if (res?.type === "error") showToast(res.message, true);
        } finally {
          cnPendingGuess.submitting = false;
        }
      });
    });
    document.getElementById("cn-end-turn-btn")?.addEventListener("click", () => {
      sendAction({ type: "cn_end_turn" });
    });
    document.getElementById("cn-new-board")?.addEventListener("click", async () => {
      const res = await sendAction({ type: "next_round" });
      if (res?.type === "error") showToast(res.message, true);
    });
    document.getElementById("cn-back-lobby")?.addEventListener("click", () => {
      sendAction({ type: "reset_game" });
    });
    document.getElementById("cn-request-hint-btn")?.addEventListener("click", async () => {
      const res = await sendAction({ type: "cn_request_hint" });
      if (res?.type === "error") showToast(res.message, true);
      else if (res?.noHints || (res?.ok && Array.isArray(res.hints) && res.hints.length === 0)) {
        showToast(res.message || "No safe clue hints found — your hint charge wasn't used.");
      }
    });
    const highlightHintWords = (wordsCsv) => {
      const targetSet = new Set(
        String(wordsCsv || "")
          .split(",")
          .map((w) => w.trim().toUpperCase())
          .filter(Boolean)
      );
      document.querySelectorAll(".cn-card").forEach((cardEl) => {
        const w = (cardEl.querySelector(".cn-word-en")?.textContent || "").trim().toUpperCase();
        cardEl.classList.toggle("cn-hint-highlight", targetSet.size > 0 && targetSet.has(w));
      });
    };
    document.querySelectorAll(".cn-hint-chip").forEach((chip) => {
      chip.addEventListener("mouseenter", () => highlightHintWords(chip.dataset.cnHintWords));
      chip.addEventListener("mouseleave", () => highlightHintWords(""));
      chip.addEventListener("click", () => {
        const clueInput = document.getElementById("cn-clue-word");
        const countSel = document.getElementById("cn-clue-count");
        highlightHintWords(chip.dataset.cnHintWords);
        if (clueInput) {
          clueInput.value = chip.dataset.cnHintClue || "";
          clueInput.focus();
        }
        if (countSel && chip.dataset.cnHintCount) {
          countSel.value = chip.dataset.cnHintCount;
        }
      });
    });
  }

  // --- Clean URL Router (History API) ---
  let applyingPopState = false;

  function computeCurrentPath() {
    if (state.room && state.room.code) {
      return `/room/${encodeURIComponent(state.room.code)}`;
    }
    if (state.view === "custom" && state.customFrameGame) {
      return `/game/${encodeURIComponent(state.customFrameGame.id)}`;
    }
    if (state.view === "bubble") {
      return "/game/bubble-hop";
    }
    if (state.view === "feedback") {
      return "/feedback";
    }
    if (state.view === "admin") {
      const adminTab = window.ChaiAdmin?.getActiveTab?.();
      return adminTab === "releases" ? "/releases" : "/admin";
    }
    if (state.view === "arcade" && state.pendingJoinCode) {
      return `/?room=${encodeURIComponent(state.pendingJoinCode)}`;
    }
    return "/";
  }

  function syncUrl(replace = false) {
    if (applyingPopState || !window.history?.pushState) return;
    const next = computeCurrentPath();
    const current = window.location.pathname + window.location.search + (next.includes("#") ? window.location.hash : "");
    if (current === next) return;
    if (replace) window.history.replaceState(null, "", next);
    else window.history.pushState(null, "", next);
  }

  async function applyRouteFromUrl() {
    const pathname = window.location.pathname || "/";

    if (pathname === "/admin" || pathname === "/analytics" || pathname === "/releases" || pathname === "/issues") {
      if (state.serverInfo?.isStaging) {
        const prodUrl = (state.serverInfo.productionUrl || "https://chillinwithchai.fun").replace(/\/+$/, "");
        window.location.replace(`${prodUrl}/admin#releases`);
        return;
      }
      const hash = (window.location.hash || "").replace(/^#/, "").toLowerCase();
      if (pathname === "/releases" || pathname === "/issues" || hash === "releases" || hash === "changes") {
        window.ChaiAdmin?.setActiveTab?.("releases", { silent: true });
      } else {
        window.ChaiAdmin?.setActiveTab?.("analytics", { silent: true });
      }
      state.view = "admin";
      state.customFrameGame = null;
      clearPendingJoin();
      return;
    }

    if (
      pathname === "/feedback" ||
      pathname === "/report" ||
      pathname === "/bugs" ||
      pathname === "/ideas" ||
      pathname === "/studio" ||
      pathname.startsWith("/studio/") ||
      pathname === "/invites"
    ) {
      state.view = "feedback";
      state.customFrameGame = null;
      clearPendingJoin();
      if (pathname === "/bugs") window.ChaiFeedback?.setKind("bug");
      else if (pathname === "/ideas") window.ChaiFeedback?.setKind("feature");
      return;
    }

    if (pathname.startsWith("/game/")) {
      const gid = decodeURIComponent(pathname.slice("/game/".length).split("/")[0] || "");
      if (gid === "bubble-hop") {
        state.view = "bubble";
        return;
      }
      const g = state.arcadeGames.find((x) => x.id === gid);
      if (g && g.template === "custom-code") {
        state.customFrameGame = { id: gid, title: g.title, mode: "live" };
        state.view = "custom";
        return;
      }
    }

    state.view = "arcade";
    state.customFrameGame = null;
    const urlRoom = extractRoomCodeFromLocation();
    if (urlRoom && !state.room) {
      if (state.pendingJoinCode !== urlRoom) {
        state.pendingJoinCode = urlRoom;
        state.pendingJoinPreview = null;
        state.pendingJoinEditCode = false;
        loadJoinRoomPreview(urlRoom);
      }
    } else if (!urlRoom) {
      clearPendingJoin();
    }
  }

  // --- Main Render ---
  function render() {
    updateTopbar();
    syncUrl();
    const root = document.getElementById("view-root");
    if (!root) return;

    const wasTyping = document.activeElement && document.activeElement.id === "answer-input";
    const selStart = wasTyping ? document.activeElement.selectionStart : null;

    if (state.room) {
      const phase = state.room.phase;
      if (state.room.template === "bubble-pop" && phase === "writing") {
        // Keep the player's live canvas mounted across SSE score/opponent updates!
        const existingCanvas = document.getElementById("bubble-mp-canvas");
        const me = getMe();
        if (existingCanvas && me && !me.eliminated && activeBubbleGame && activeBubbleGame.canvas === existingCanvas) {
          const s = document.getElementById("bh-mp-score");
          const p = document.getElementById("bh-mp-popped");
          const st = document.getElementById("bh-mp-streak");
          const opp = document.getElementById("bh-mp-opponents");
          if (s) s.textContent = me.score;
          if (p) p.textContent = me.popped || 0;
          if (st) st.textContent = me.streak || 0;
          if (opp) {
            opp.innerHTML = state.room.players
              .map(
                (pl) => `
              <div class="player-chip ${pl.eliminated ? "disconnected" : ""}">
                <div class="avatar-dot" style="background:${esc(pl.color)}">${esc(initials(pl.name))}</div>
                <div class="player-meta">
                  <div class="player-name">${esc(pl.name)}</div>
                  <div class="player-sub">${pl.eliminated ? "OUT" : `${"❤️".repeat(Math.max(0, pl.lives))} • ${pl.score} pts`}</div>
                </div>
              </div>`
              )
              .join("");
          }
          if (me.currentWord && me.currentWord !== mpBubbleWord) {
            mpBubbleWord = me.currentWord;
            activeBubbleGame.setTargetWord(me.currentWord, me.bubbleDuration || 8);
          }
          return;
        }
        root.innerHTML = renderBubbleMultiplayer(state.room);
        mountBubbleMultiplayer();
        return;
      }
      stopBubbleGame();
      mpBubbleWord = "";
      if (state.room.template === "starshot" && phase === "reveal") {
        const ssKey = `${state.room.code}:${state.room.round}`;
        const existingCanvas = document.getElementById("starshot-canvas");
        if (existingCanvas && activeStarshotLaunch && activeStarshotKey === ssKey && activeStarshotLaunch.canvas === existingCanvas) {
          activeStarshotLaunch.setResults(state.room.starshotResults || [], { fromPad: false });
          const listEl = document.getElementById("ss-results-list");
          if (listEl) {
            listEl.innerHTML = renderStarshotResultCards(state.room);
            bindStarshotOverrideEvents();
          }
          const lockBtn = document.getElementById("btn-lock-scores");
          if (lockBtn) {
            const pendingCnt = (state.room.starshotResults || []).filter((r) => r.validating).length;
            lockBtn.textContent = pendingCnt > 0 ? `🛰️ Verifying ${pendingCnt}… (Award Now →)` : "Award Launch Points →";
          }
          return;
        }
        stopStarshotLaunch();
        root.innerHTML = renderStarshotReveal(state.room);
        const canvas = document.getElementById("starshot-canvas");
        if (canvas && window.StarshotLaunch) {
          activeStarshotLaunch = new window.StarshotLaunch(canvas, state.room.starshotResults || []);
          activeStarshotKey = ssKey;
        }
        bindRoomEvents("reveal");
        return;
      }
      stopStarshotLaunch();
      if (state.room.template === "codenames") {
        const clueInput = document.getElementById("cn-clue-word");
        const wasClueTyping = document.activeElement && clueInput && document.activeElement === clueInput;
        const clueVal = clueInput ? clueInput.value : "";
        const clueCountEl = document.getElementById("cn-clue-count");
        const clueCountVal = clueCountEl ? clueCountEl.value : "2";
        if (phase === "lobby") root.innerHTML = renderCodenamesLobby(state.room);
        else root.innerHTML = renderCodenamesPlay(state.room);
        bindCodenamesEvents(state.room);
        if (wasClueTyping) {
          const nextInput = document.getElementById("cn-clue-word");
          const nextCount = document.getElementById("cn-clue-count");
          if (nextInput) {
            nextInput.value = clueVal;
            nextInput.focus();
          }
          if (nextCount) nextCount.value = clueCountVal;
        }
        return;
      }
      if (phase === "lobby") root.innerHTML = renderLobby(state.room);
      else if (phase === "writing") root.innerHTML = renderWriting(state.room);
      else if (phase === "voting") root.innerHTML = renderVoting(state.room);
      else if (phase === "reveal") root.innerHTML = renderReveal(state.room);
      else if (phase === "scored") root.innerHTML = renderScored(state.room);
      else if (phase === "finished") root.innerHTML = renderFinished(state.room);
      bindRoomEvents(phase);
      if (phase === "writing" && wasTyping) {
        const input = document.getElementById("answer-input");
        if (input) {
          input.focus();
          if (selStart !== null) {
            try { input.setSelectionRange(selStart, selStart); } catch {}
          }
        }
      }
      return;
    }

    if (state.view === "custom" && state.customFrameGame) {
      stopBubbleGame();
      stopStarshotLaunch();
      const fg = state.customFrameGame;
      root.innerHTML = `
        <section class="bubble-stage" style="max-width:1100px;">
          <div class="bubble-hud" style="gap:8px;">
            <div style="font-size:1.05rem;">${esc(fg.title)} <span class="pill pill-round" style="margin-left:6px;">Live</span></div>
            <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
              <button id="btn-custom-exit" class="btn btn-ghost btn-sm">← Back</button>
            </div>
          </div>
          <div class="bubble-canvas-wrap" style="height:min(76dvh,680px); background:#eef2ff;">
            <iframe
              src="/api/arcade/custom-html?id=${encodeURIComponent(fg.id)}&mode=live"
              sandbox="allow-scripts"
              title="${esc(fg.title)}"
              style="width:100%; height:100%; border:0; display:block;"
            ></iframe>
          </div>
        </section>
      `;
      document.getElementById("btn-custom-exit")?.addEventListener("click", () => {
        state.customFrameGame = null;
        state.view = "arcade";
        render();
      });
      return;
    }

    if (state.view !== "admin") {
      window.ChaiAdmin?.unmount();
    }
    if (state.view === "bubble") {
      stopStarshotLaunch();
      root.innerHTML = renderBubbleView();
      mountBubbleGame();
    } else if (state.view === "admin" && window.ChaiAdmin) {
      stopBubbleGame();
      stopStarshotLaunch();
      root.innerHTML = window.ChaiAdmin.renderFullView();
      window.ChaiAdmin.mountFullView();
    } else if (state.view === "feedback" && window.ChaiFeedback) {
      stopBubbleGame();
      stopStarshotLaunch();
      root.innerHTML = window.ChaiFeedback.renderFullView();
      window.ChaiFeedback.mountFullView();
    } else {
      stopBubbleGame();
      stopStarshotLaunch();
      root.innerHTML = renderArcadeHub();
      bindArcadeEvents();
    }
  }

  function bindArcadeEvents() {
    const openFeedbackHub = () => {
      clearPendingJoin();
      state.view = "feedback";
      render();
    };
    document.getElementById("btn-hero-feedback")?.addEventListener("click", openFeedbackHub);
    document.getElementById("card-feedback-hub")?.addEventListener("click", openFeedbackHub);
    document.getElementById("card-feedback-hub")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openFeedbackHub();
      }
    });
    document.getElementById("btn-hero-host")?.addEventListener("click", () => {
      document.getElementById("arcade-games-grid")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });

    const codeInput = document.getElementById("join-code");
    if (codeInput && codeInput.type !== "hidden") {
      const normalizeCodeField = () => {
        const extracted = extractRoomCodeFromInput(codeInput.value);
        if (extracted !== codeInput.value) codeInput.value = extracted;
      };
      codeInput.addEventListener("input", normalizeCodeField);
      codeInput.addEventListener("paste", () => setTimeout(normalizeCodeField, 0));
    }

    document.getElementById("btn-edit-join-code")?.addEventListener("click", () => {
      state.pendingJoinEditCode = true;
      render();
      const ci = document.getElementById("join-code");
      if (ci) {
        ci.focus();
        ci.select();
      }
    });

    document.getElementById("btn-browse-arcade")?.addEventListener("click", () => {
      clearPendingJoin();
      render();
    });

    if (state.pendingJoinCode && !state.pendingJoinEditCode) {
      const nameInput = document.getElementById("join-name");
      if (nameInput && !nameInput.value && document.activeElement !== nameInput) {
        setTimeout(() => nameInput.focus(), 30);
      }
    }

    document.getElementById("join-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      window.soundFX.init();
      const name = (document.getElementById("join-name")?.value || "").trim();
      const rawCode = (document.getElementById("join-code")?.value || "").trim();
      const code = extractRoomCodeFromInput(rawCode);
      if (!name) {
        showToast("Please enter your name first.", true);
        document.getElementById("join-name")?.focus();
        return;
      }
      if (!code || code.length < 4) {
        showToast("Enter a valid 4-letter room code or join link.", true);
        document.getElementById("join-code")?.focus();
        return;
      }
      saveSession({ lastName: name });
      const submitBtn = document.getElementById("btn-join-submit");
      const origLabel = submitBtn ? submitBtn.textContent : "";
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Joining…";
      }
      const data = await sendAction({ type: "join_room", code, name, attribution: getAttribution() });
      if (data && data.code) {
        clearPendingJoin();
        state.roomCode = data.code;
        state.role = "player";
        saveSession({ roomCode: data.code, role: "player", clientId: state.clientId });
        connectSSE();
      } else if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = origLabel;
      }
    });

    document.querySelectorAll("[data-play-game]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        window.soundFX.init();
        const gameId = btn.dataset.playGame;
        const tmpl = btn.dataset.gameTemplate;
        if (tmpl === "bubble-pop") {
          apiFetch("/api/arcade/track-play", {
            method: "POST",
            body: JSON.stringify({ gameId }),
          }).catch(() => {});
          state.view = "bubble";
          render();
          return;
        }
        if (tmpl === "custom-code") {
          apiFetch("/api/arcade/track-play", {
            method: "POST",
            body: JSON.stringify({ gameId }),
          }).catch(() => {});
          const g = state.arcadeGames.find((x) => x.id === gameId);
          state.customFrameGame = { id: gameId, title: g ? g.title : "Custom Game", mode: "live" };
          state.view = "custom";
          render();
          return;
        }
        const data = await sendAction({ type: "create_room", gameId, attribution: getAttribution() });
        if (data && data.code) {
          state.roomCode = data.code;
          state.role = "host";
          saveSession({ roomCode: data.code, role: "host", clientId: state.clientId });
          connectSSE();
        }
      });
    });
  }

  function bindStarshotOverrideEvents() {
    document.querySelectorAll("[data-ss-override]").forEach((sel) => {
      sel.addEventListener("change", () => {
        sendAction({
          type: "starshot_override_tier",
          playerId: sel.dataset.ssOverride,
          tier: sel.value,
        });
      });
    });
    document.querySelectorAll("[data-ss-revalidate]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendAction({
          type: "starshot_revalidate",
          playerId: btn.dataset.ssRevalidate,
        });
      });
    });
  }

  function bindRoomEvents(phase) {
    if (phase !== "writing" && phase !== "reveal") {
      stopHostAudio();
      hostAudioLastPromptKey = "";
    }
    if ((phase === "writing" || phase === "reveal") && state.room?.isHost && state.room?.currentPrompt?.audioUrl) {
      const pr = state.room.currentPrompt;
      const statusEl = document.getElementById("host-audio-status");
      const onAudioState = (st) => {
        if (!statusEl) return;
        if (st === "playing") statusEl.textContent = "🔊 Playing on Host screen…";
        else if (st === "ended") statusEl.textContent = "Clip finished — tap Play Tune to replay";
        else if (st === "blocked") statusEl.textContent = "Tap ▶ Play Tune to start audio on Host screen";
      };
      document.getElementById("btn-host-audio-play")?.addEventListener("click", () => {
        playHostAudio(pr.audioUrl, pr.clipSeconds || 15, onAudioState);
      });
      document.getElementById("btn-host-audio-stop")?.addEventListener("click", () => {
        stopHostAudio();
        if (statusEl) statusEl.textContent = "Paused — tap ▶ Play Tune to play";
      });
      const promptKey = `${state.room.code}:${state.room.round}:${pr.id || pr.audioUrl}`;
      if (phase === "writing" && hostAudioLastPromptKey !== promptKey) {
        hostAudioLastPromptKey = promptKey;
        playHostAudio(pr.audioUrl, pr.clipSeconds || 15, onAudioState);
      }
    }
    if (phase === "lobby") {
      bindShareLinkEvents(state.room);
      bindHostJoinForm();
      document.querySelectorAll("[data-kick-id]").forEach((btn) => {
        btn.addEventListener("click", () => sendAction({ type: "kick_player", playerId: btn.dataset.kickId }));
      });
      document.querySelectorAll("[data-trivia-play-mode]").forEach((btn) => {
        btn.addEventListener("click", () =>
          sendAction({ type: "update_settings", playMode: btn.dataset.triviaPlayMode })
        );
      });
      document.querySelectorAll("[data-trivia-team-count]").forEach((btn) => {
        btn.addEventListener("click", () =>
          sendAction({ type: "update_settings", teamCount: Number(btn.dataset.triviaTeamCount) })
        );
      });
      document.querySelectorAll("[data-trivia-rounds-per-team]").forEach((btn) => {
        btn.addEventListener("click", () =>
          sendAction({ type: "update_settings", roundsPerTeam: Number(btn.dataset.triviaRoundsPerTeam) })
        );
      });
      document.querySelectorAll("[data-target-score]").forEach((btn) => {
        btn.addEventListener("click", () => sendAction({ type: "update_settings", targetScore: Number(btn.dataset.targetScore) }));
      });
      document.querySelectorAll("[data-timer-sec]").forEach((btn) => {
        btn.addEventListener("click", () => sendAction({ type: "update_settings", timerSeconds: Number(btn.dataset.timerSec) }));
      });
      document.querySelectorAll("[data-live-val]").forEach((btn) => {
        btn.addEventListener("click", () =>
          sendAction({ type: "update_settings", liveValidation: btn.dataset.liveVal === "true" })
        );
      });
      document.getElementById("btn-add-bots")?.addEventListener("click", async () => {
        await sendAction({ type: "add_bots", count: 2 });
        showToast("Added simulated bot players!");
      });
      document.getElementById("btn-start-game")?.addEventListener("click", () => {
        window.soundFX.init();
        sendAction({ type: "start_game" });
      });
    }

    if (phase === "writing") {
      const input = document.getElementById("answer-input");
      if (input) {
        input.addEventListener("input", () => {
          state.draftAnswer = input.value;
          const preview = document.getElementById("cue-blank-preview");
          if (preview) {
            const val = input.value.trim().toUpperCase();
            preview.textContent = val || "\u00a0";
            preview.classList.toggle("filled", Boolean(val));
          }
        });
      }
      document.getElementById("answer-form")?.addEventListener("submit", (e) => {
        e.preventDefault();
        const val = (document.getElementById("answer-input")?.value || "").trim();
        if (!val) return showToast("Type an answer first!", true);
        sendAction({ type: "submit_answer", answer: val });
      });
      document.querySelectorAll("[data-trivia-idx]").forEach((btn) => {
        btn.addEventListener("click", () => sendAction({ type: "submit_answer", answer: btn.dataset.triviaIdx }));
      });
      document.getElementById("btn-unlock-answer")?.addEventListener("click", () => sendAction({ type: "unlock_answer" }));
      document.getElementById("btn-skip-prompt")?.addEventListener("click", () => sendAction({ type: "skip_prompt" }));
      document.getElementById("btn-reveal-now")?.addEventListener("click", () => sendAction({ type: "reveal_now" }));
    }

    if (phase === "voting") {
      document.querySelectorAll("[data-vote-id]").forEach((btn) => {
        btn.addEventListener("click", () => sendAction({ type: "submit_vote", entryId: btn.dataset.voteId }));
      });
      document.getElementById("btn-reveal-now")?.addEventListener("click", () => sendAction({ type: "reveal_now" }));
    }

    if (phase === "reveal") {
      document.querySelectorAll("[data-split-player]").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          sendAction({ type: "split_player", groupId: btn.dataset.splitGroup, playerId: btn.dataset.splitPlayer });
        });
      });
      if (state.room.isHost && state.room.template === "blank-slate") {
        document.getElementById("btn-cancel-merge")?.addEventListener("click", () => {
          state.selectedGroupId = null;
          render();
        });
        document.querySelectorAll("[data-group-id]").forEach((card) => {
          card.addEventListener("click", () => {
            const gid = card.dataset.groupId;
            if (!state.selectedGroupId) {
              state.selectedGroupId = gid;
              render();
            } else if (state.selectedGroupId === gid) {
              state.selectedGroupId = null;
              render();
            } else {
              const sourceGroupId = state.selectedGroupId;
              state.selectedGroupId = null;
              sendAction({ type: "merge_groups", sourceGroupId, targetGroupId: gid });
            }
          });
        });
      }
      if (state.room.template === "starshot") {
        document.getElementById("btn-ss-replay")?.addEventListener("click", () => {
          if (activeStarshotLaunch) activeStarshotLaunch.replay();
        });
        bindStarshotOverrideEvents();
      }
      document.getElementById("btn-lock-scores")?.addEventListener("click", () => sendAction({ type: "lock_scores" }));
    }

    if (phase === "scored") {
      document.getElementById("btn-next-round")?.addEventListener("click", () => sendAction({ type: "next_round" }));
    }

    if (phase === "finished") {
      const finishedRoom = state.room;
      const canvas = document.getElementById("winner-card-canvas");
      if (canvas && finishedRoom) {
        drawWinnerCardCanvas(canvas, finishedRoom);
      }

      const copyRecapText = async () => {
        const recap = buildWinnerRecapText(finishedRoom);
        let copied = false;
        try {
          await navigator.clipboard.writeText(recap);
          copied = true;
        } catch {
          try {
            const ta = document.createElement("textarea");
            ta.value = recap;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            copied = document.execCommand("copy");
            document.body.removeChild(ta);
          } catch {}
        }
        return copied;
      };

      const downloadCardPng = async () => {
        if (!canvas) return false;
        const safeSlug = String(finishedRoom?.gameId || "game").replace(/[^a-z0-9-]+/gi, "-");
        const filename = `chilling-with-chai-${safeSlug}-winner.png`;
        const blob = await exportWinnerCardBlob(canvas);
        const link = document.createElement("a");
        if (blob) {
          const objUrl = URL.createObjectURL(blob);
          link.href = objUrl;
          link.download = filename;
          document.body.appendChild(link);
          link.click();
          document.body.removeChild(link);
          setTimeout(() => URL.revokeObjectURL(objUrl), 2500);
          return true;
        }
        try {
          link.href = canvas.toDataURL("image/png");
          link.download = filename;
          document.body.appendChild(link);
          link.click();
          document.body.removeChild(link);
          return true;
        } catch {
          return false;
        }
      };

      document.getElementById("btn-share-result")?.addEventListener("click", async () => {
        trackShareEvent("winner_card_share", "post_game", finishedRoom);
        const recap = buildWinnerRecapText(finishedRoom);
        const title = `${finishedRoom?.gameTitle || "Chilling with Chai"} — Winner!`;
        if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
          try {
            const blob = await exportWinnerCardBlob(canvas);
            if (blob && typeof File === "function") {
              const file = new File([blob], "chilling-with-chai-winner.png", { type: "image/png" });
              if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
                await navigator.share({ title, text: recap, files: [file] });
                return;
              }
            }
            await navigator.share({ title, text: recap });
            return;
          } catch (err) {
            if (err && err.name === "AbortError") return;
          }
        }
        const saved = await downloadCardPng();
        const copied = await copyRecapText();
        if (saved && copied) {
          showToast("Winner card saved & recap copied — ready to share!");
        } else if (copied) {
          showToast("Winner recap copied — ready to share!");
        } else if (saved) {
          showToast("Winner card PNG downloaded!");
        }
      });

      document.getElementById("btn-copy-recap")?.addEventListener("click", async () => {
        trackShareEvent("winner_recap_copy", "post_game", finishedRoom);
        const copied = await copyRecapText();
        const btn = document.getElementById("btn-copy-recap");
        if (copied && btn) {
          const orig = "📋 Copy Recap";
          btn.textContent = "✓ Recap Copied!";
          setTimeout(() => {
            const cur = document.getElementById("btn-copy-recap");
            if (cur) cur.textContent = orig;
          }, 2200);
        }
        showToast(copied ? "Winner recap copied — paste into WhatsApp or SMS!" : "Could not copy recap.");
      });

      document.getElementById("btn-download-card")?.addEventListener("click", async () => {
        trackShareEvent("winner_card_download", "post_game", finishedRoom);
        const saved = await downloadCardPng();
        showToast(saved ? "Winner card PNG saved!" : "Could not export winner card.");
      });

      document.getElementById("btn-replay-confetti")?.addEventListener("click", () => {
        launchConfetti(140);
        window.soundFX.win();
      });
      document.getElementById("btn-play-again")?.addEventListener("click", () => sendAction({ type: "reset_game" }));
    }
  }

  const GAME_RULES_CATALOG = [
    {
      key: "starshot",
      match: (id, tpl) => id === "starshot" || tpl === "starshot",
      icon: "🌠",
      badgeClass: "badge-card",
      title: "Shooting Stars",
      summary: "Think obscure! Type the rarest valid answer you know (auto spell-checked) to launch your rocket farthest.",
      details: [
        "<strong>How rounds work:</strong> Everyone secretly submits an answer to the prompt before the timer runs out.",
        "<strong>Scoring:</strong> Niche, rarer answers blast farther into deep space for up to <strong>+100 pts (1,000 km)</strong>; common answers score less.",
        "<strong>Host controls:</strong> The host can adjust an answer's rarity tier during reveal if needed.",
      ],
    },
    {
      key: "codenames",
      match: (id, tpl) => id === "english-codenames" || id === "telugu-codenames" || tpl === "codenames",
      icon: "🕵️",
      badgeClass: "badge-teal",
      title: "Codenames (English & తెలుగు)",
      summary: "Split into Red & Blue teams. One Spymaster sees the color key and gives clues while Operatives tap matching words on the board.",
      details: [
        "<strong>Spymaster role:</strong> Sees the full 5×5 color key (keep your screen hidden!) and gives a <strong>one-word clue + number</strong>.",
        "<strong>Operative role:</strong> Discusses and taps words matching the clue (up to clue count + 1 guesses, or End Turn anytime).",
        "<strong>Win / Loss:</strong> First team to reveal all of their team's words wins. Tapping the <strong>☠ Assassin</strong> card ends the game immediately!",
      ],
    },
    {
      key: "trivia-showdown",
      match: (id) => id === "trivia-showdown",
      icon: "🎯",
      badgeClass: "badge-gold",
      title: "Trivia Showdown",
      summary: "555 questions across two modes: Solo Sprint (speed bonus race) or Team Blitz (rapid-fire team turns with Scribes).",
      details: [
        "<strong>Solo Sprint:</strong> Everyone answers at once. Fast correct answers earn a speed bonus — first player to reach the target score wins.",
        "<strong>Team Blitz:</strong> Teams take alternating timed lightning turns across 1–5 equal rounds. Each team's <strong>Scribe</strong> submits answers for the squad; most points wins!",
      ],
    },
    {
      key: "flag-quest",
      match: (id) => id === "flag-quest",
      icon: "🏁",
      badgeClass: "badge-gold",
      title: "Flag Quest",
      summary: "Guess from 155 world flags! Fast, friendly geography rounds for the whole room.",
      details: [
        "<strong>How rounds work:</strong> A world flag appears on every screen — pick the matching country before time runs out.",
        "<strong>Scoring:</strong> Correct answers score <strong>+3 pts</strong>; wrong answers earn <strong>0</strong> (no penalty).",
      ],
    },
    {
      key: "melody-movie-maestro",
      match: (id) => id === "melody-movie-maestro",
      icon: "🎵",
      badgeClass: "badge-card",
      title: "Melody Maestro",
      summary: "Hear a 15-second Hollywood, Bollywood, or Telugu movie song clip on the host screen and guess the film fast on your phone!",
      details: [
        "<strong>Host audio:</strong> Music plays on the <strong>Host screen</strong> (TV/laptop) so everyone listens together.",
        "<strong>Scoring:</strong> Tap the right movie on your phone — faster answers earn <strong>speed bonuses</strong> and consecutive hits build <strong>streak bonuses</strong>.",
      ],
    },
    {
      key: "great-minds",
      match: (id, tpl) => id === "great-minds" || id === "word-blitz" || tpl === "blank-slate",
      icon: "🧠",
      badgeClass: "badge-card",
      title: "Great Minds",
      summary: "Complete the blank with one word. Match exactly 1 friend for +3, or 3+ players for +1.",
      details: [
        "<strong>How rounds work:</strong> Fill in the blank secretly with one word (auto spell-check groups minor typos).",
        "<strong>Scoring:</strong> Match <strong>exactly 1 friend</strong> for <strong>+3 pts</strong>; match <strong>2+ friends</strong> (group of 3+) for <strong>+1 pt</strong>; unique answers earn <strong>0</strong>.",
        "<strong>Host reveal:</strong> The host can tap two word cards to merge close answers before awarding points.",
      ],
    },
    {
      key: "quick-bluff",
      match: (id, tpl) => id === "quick-bluff" || tpl === "prompt-vote",
      icon: "🎭",
      badgeClass: "badge-gold",
      title: "Quick Bluff",
      summary: "Write the funniest answer secretly, then vote anonymously. Each vote you win earns +2.",
      details: [
        "<strong>Write & Vote:</strong> Everyone submits a witty answer to the prompt, then votes anonymously for their favorite (no voting for yourself).",
        "<strong>Scoring:</strong> Every vote your answer receives earns <strong>+2 pts</strong>.",
      ],
    },
    {
      key: "bubble-hop",
      match: (id, tpl) => id === "bubble-hop" || tpl === "bubble-pop",
      icon: "🫧",
      badgeClass: "badge-teal",
      title: "Bubble Hop",
      summary: "Keep your stick figure standing! Type the word inside each bubble before it pops.",
      details: [
        "<strong>How to play:</strong> Words float up inside bubbles — type the matching word cleanly before the bubble bursts.",
        "<strong>Scoring:</strong> Pop bubbles quickly to chain combos and stay alive longest.",
      ],
    },
  ];

  function renderRulesModal() {
    const titleEl = document.getElementById("rules-title");
    const bodyEl = document.getElementById("rules-modal-body");
    if (!bodyEl) return;

    let activeEntry = null;
    let activeTitle = "";
    let modeNote = "";

    if (state.room) {
      const gid = state.room.gameId || "";
      const tpl = state.room.template || "";
      activeEntry = GAME_RULES_CATALOG.find((g) => g.match(gid, tpl)) || null;
      activeTitle = state.room.gameTitle || activeEntry?.title || "Current Game";
      if (activeEntry?.key === "trivia-showdown") {
        const isTeams = state.room.triviaMode === "teams" || state.room.settings?.triviaMode === "teams";
        modeNote = isTeams
          ? "Active mode: <strong>Team Blitz</strong> — alternate timed rounds with your team's Scribe."
          : "Active mode: <strong>Solo Sprint</strong> — race to the target score with speed bonuses.";
      } else if (activeEntry?.key === "codenames" && state.room.codenames) {
        const cn = state.room.codenames;
        if (cn.viewerIsSpymaster) {
          modeNote = "Your role: <strong>🔑 Spymaster</strong> — give one-word clues and keep your key screen hidden.";
        } else if (cn.viewerTeam) {
          modeNote = `Your role: <strong>👥 ${cn.viewerTeam === "red" ? "Red" : "Blue"} Operative</strong> — tap words matching your Spymaster's clue.`;
        }
      }
    } else if (state.view === "bubble") {
      activeEntry = GAME_RULES_CATALOG.find((g) => g.key === "bubble-hop") || null;
      activeTitle = activeEntry?.title || "Bubble Hop";
    } else if (state.view === "custom" && state.customFrameGame) {
      const gid = state.customFrameGame.id || "";
      activeEntry = GAME_RULES_CATALOG.find((g) => g.match(gid, "")) || null;
      activeTitle = state.customFrameGame.title || activeEntry?.title || "Current Game";
    }

    const renderRow = (g) => `
      <div class="rule-row">
        <span class="rule-badge ${g.badgeClass}" aria-hidden="true">${g.icon}</span>
        <div>
          <strong>${esc(g.title)}</strong>
          <p>${g.summary}</p>
        </div>
      </div>`;

    const tipHtml = `<p class="rule-tip"><strong>Have an idea or spotted a bug?</strong> Tap <strong>Help improve</strong> in the top bar anytime mid-game — similar asks get upvoted automatically without interrupting your round.</p>`;

    if (activeEntry) {
      if (titleEl) titleEl.textContent = `How to Play — ${activeTitle}`;
      const others = GAME_RULES_CATALOG.filter((g) => g.key !== activeEntry.key);
      bodyEl.innerHTML = `
        <div class="rule-active-card">
          <div class="rule-active-head">
            <span class="rule-badge ${activeEntry.badgeClass}" aria-hidden="true">${activeEntry.icon}</span>
            <div>
              <span class="rule-active-kicker">Current Game</span>
              <h3>${esc(activeTitle)}</h3>
            </div>
          </div>
          <p class="rule-active-summary">${activeEntry.summary}</p>
          ${modeNote ? `<div class="rule-mode-callout">${modeNote}</div>` : ""}
          <ul class="rule-detail-list">
            ${activeEntry.details.map((d) => `<li>${d}</li>`).join("")}
          </ul>
        </div>
        <details class="rule-others">
          <summary>Other Arcade Games (${others.length})</summary>
          <div class="rule-others-list">
            ${others.map(renderRow).join("")}
          </div>
        </details>
        ${tipHtml}
      `;
      return;
    }

    if (titleEl) titleEl.textContent = "How to Play";
    bodyEl.innerHTML = `
      <p class="rule-intro">
        Pick any game in the arcade to start a room — no accounts needed. Friends join instantly by scanning the <strong>QR code</strong> or entering the <strong>4-letter room code</strong> on any phone, tablet, or laptop.
      </p>
      ${GAME_RULES_CATALOG.map(renderRow).join("")}
      ${tipHtml}
    `;
  }

  function bindGlobalEvents() {
    const rulesModal = document.getElementById("rules-modal");
    const renameModal = document.getElementById("rename-modal");
    const renameInput = document.getElementById("rename-input");

    document.getElementById("btn-home")?.addEventListener("click", () => {
      if (state.room) return;
      stopBubbleGame();
      clearPendingJoin();
      state.view = "arcade";
      render();
    });
    document.getElementById("btn-nav-arcade")?.addEventListener("click", async () => {
      stopBubbleGame();
      clearPendingJoin();
      state.view = "arcade";
      await loadArcadeGames();
      render();
    });
    document.getElementById("btn-nav-admin")?.addEventListener("click", () => {
      if (!state.isOwnerAdmin || state.serverInfo?.isStaging) return;
      stopBubbleGame();
      clearPendingJoin();
      window.ChaiAdmin?.setActiveTab?.("analytics", { silent: true });
      state.view = "admin";
      render();
    });
    document.getElementById("btn-nav-releases")?.addEventListener("click", () => {
      if (!state.isOwnerAdmin || state.serverInfo?.isStaging) return;
      stopBubbleGame();
      clearPendingJoin();
      window.ChaiAdmin?.setActiveTab?.("releases", { silent: true });
      state.view = "admin";
      render();
    });
    document.getElementById("btn-nav-feedback")?.addEventListener("click", () => {
      stopBubbleGame();
      clearPendingJoin();
      state.view = "feedback";
      render();
    });
    document.getElementById("btn-ingame-feedback")?.addEventListener("click", () => {
      window.ChaiFeedback?.openDrawer();
    });

    document.getElementById("btn-rules")?.addEventListener("click", () => {
      renderRulesModal();
      rulesModal?.classList.remove("hidden");
    });
    rulesModal?.querySelectorAll("[data-close-modal]").forEach((el) => el.addEventListener("click", () => rulesModal.classList.add("hidden")));

    document.getElementById("btn-edit-name")?.addEventListener("click", () => {
      const me = getMe();
      if (!me || !renameModal || !renameInput) return;
      renameInput.value = me.name;
      renameModal.classList.remove("hidden");
      setTimeout(() => { renameInput.focus(); renameInput.select(); }, 20);
    });
    renameModal?.querySelectorAll("[data-close-rename]").forEach((el) => el.addEventListener("click", () => renameModal.classList.add("hidden")));
    document.getElementById("rename-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const newName = (renameInput?.value || "").trim();
      if (!newName) return showToast("Enter a valid name.", true);
      const res = await sendAction({ type: "rename_player", name: newName });
      if (res && res.ok) {
        saveSession({ lastName: newName });
        renameModal?.classList.add("hidden");
        showToast(`Renamed to ${newName}`);
      }
    });

    document.getElementById("btn-theme")?.addEventListener("click", () => {
      applyTheme(state.theme === "dark" ? "light" : "dark", true);
    });

    if (window.matchMedia) {
      const darkMedia = window.matchMedia("(prefers-color-scheme: dark)");
      const onSchemeChange = (e) => {
        if (!getSavedTheme()) {
          applyTheme(e.matches ? "dark" : "light", false);
        }
      };
      if (darkMedia.addEventListener) {
        darkMedia.addEventListener("change", onSchemeChange);
      } else if (darkMedia.addListener) {
        darkMedia.addListener(onSchemeChange);
      }
    }

    document.getElementById("btn-mute")?.addEventListener("click", () => {
      state.muted = !state.muted;
      window.soundFX.setMuted(state.muted);
      saveSession({ muted: state.muted });
      updateTopbar();
    });

    document.getElementById("btn-leave")?.addEventListener("click", async () => {
      if (!confirm("Leave this room?")) return;
      await sendAction({ type: "leave_room" });
      disconnectRoom();
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        rulesModal?.classList.add("hidden");
        renameModal?.classList.add("hidden");
      }
    });
  }

  const ATTRIBUTION_STORAGE_KEY = "chai_attribution_v1";
  const VISIT_TRACKED_KEY = "chai_visit_tracked_v1";

  function captureFirstTouchAttribution() {
    try {
      const existing = sessionStorage.getItem(ATTRIBUTION_STORAGE_KEY);
      if (existing) {
        const parsed = JSON.parse(existing);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch {}
    const params = new URLSearchParams(window.location.search || "");
    const cleanParam = (k) => String(params.get(k) || "").trim().toLowerCase().slice(0, 64);
    let referrerHost = "";
    try {
      if (document.referrer) {
        const refHost = new URL(document.referrer).hostname.toLowerCase().replace(/^www\./, "");
        const selfHost = String(window.location.hostname || "").toLowerCase().replace(/^www\./, "");
        if (refHost && refHost !== selfHost) {
          referrerHost = refHost.slice(0, 80);
        }
      }
    } catch {}
    const attr = {
      utmSource: cleanParam("utm_source"),
      utmMedium: cleanParam("utm_medium"),
      utmCampaign: cleanParam("utm_campaign"),
      referrerHost,
    };
    try {
      sessionStorage.setItem(ATTRIBUTION_STORAGE_KEY, JSON.stringify(attr));
    } catch {}
    return attr;
  }

  function getAttribution() {
    return captureFirstTouchAttribution();
  }

  function trackGrowthEvent(event, extra = {}) {
    if (!event) return;
    try {
      fetch("/api/track", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event,
          attribution: getAttribution(),
          ...extra,
        }),
        keepalive: true,
      }).catch(() => {});
    } catch {}
  }

  window.ChaiTrackEvent = trackGrowthEvent;

  async function init() {
    applyTheme(getPreferredTheme(), false);
    const saved = loadSession();
    state.clientId = saved.clientId || genId();
    state.muted = Boolean(saved.muted);
    window.soundFX.setMuted(state.muted);
    saveSession({ clientId: state.clientId });

    captureFirstTouchAttribution();
    try {
      if (!sessionStorage.getItem(VISIT_TRACKED_KEY)) {
        sessionStorage.setItem(VISIT_TRACKED_KEY, "1");
        const pathParts = String(window.location.pathname || "").replace(/^\/+|\/+$/g, "").split("/");
        const landingGameId = pathParts[0] === "games" && pathParts[1] ? pathParts[1] : "";
        trackGrowthEvent("visit", { gameId: landingGameId });
      }
    } catch {}

    bindGlobalEvents();
    startTimerLoop();

    const infoRes = await apiFetch("/api/server-info");
    if (infoRes.ok) state.serverInfo = infoRes.data;

    await loadArcadeGames();
    // Warm open GitHub issue count quietly in the background
    window.ChaiFeedback?.loadOpenIssues(false);

    window.ChaiAdminOnAuthChange = (authed) => {
      state.isOwnerAdmin = Boolean(authed) && !state.serverInfo?.isStaging;
      updateTopbar();
    };
    window.ChaiAdminOnTabChange = () => {
      updateTopbar();
      if (state.view === "admin") {
        syncUrl(false);
      }
    };
    if (!state.serverInfo?.isStaging) {
      apiFetch("/api/analytics/config").then((res) => {
        if (res.ok && res.data?.authenticated) {
          state.isOwnerAdmin = true;
          updateTopbar();
        }
      }).catch(() => {});
    }

    const urlRoom = extractRoomCodeFromLocation();

    window.addEventListener("popstate", async () => {
      applyingPopState = true;
      await applyRouteFromUrl();
      render();
      applyingPopState = false;
    });

    if (saved.roomCode && (!urlRoom || urlRoom === saved.roomCode)) {
      state.roomCode = saved.roomCode;
      state.role = saved.role || "player";
      const data = await sendAction({ type: "rejoin", code: saved.roomCode });
      if (data && data.type === "state" && data.room) {
        connectSSE();
        return;
      }
      clearRoomSession();
      state.roomCode = null;
      state.room = null;
    }

    applyingPopState = true;
    await applyRouteFromUrl();
    render();
    applyingPopState = false;
    syncUrl(true);
  }

  init();
})();
