(() => {
  const STORAGE_KEY = "great_minds_session_v1";

  const state = {
    view: "arcade", // 'arcade' | 'studio' | 'invites'
    clientId: null,
    authToken: null,
    user: null,
    authConfig: { googleEnabled: false, googleClientId: "" },
    agentStatus: { aiEnabled: false, model: "gemini-4-hydrogen" },
    customFrameGame: null, // { id, title, mode }
    arcadeGames: [],
    rankingDate: "",
    themes: {},
    studioGames: [],
    selectedStudioGameId: null,
    studioSummary: "",
    studioTab: "dashboard", // 'dashboard' | 'edit' | 'new' | 'import' | 'invites'
    studioFilter: "all", // 'all' | 'live' | 'staging' | 'needs_build' | 'draft'
    editorTab: "quick", // 'quick' | 'details' | 'team'
    editorDraft: null, // local editable copy for Details & Content form
    studioBusy: false,
    studioError: false,
    buildActive: false,
    buildStartedAt: 0,
    buildElapsedSec: 0,
    buildTimerId: null,
    lastVerification: null, // { ok, passed, total, checks } for currently selected game
    editChat: [], // per-game Design Agent back-and-forth messages
    editChatGameId: null,
    editProposal: null, // { config, description, diff, hasChanges } — non-destructive until confirmed!
    bpView: "proposed", // 'proposed' | 'current' toggle in left blueprint panel
    stagingErrors: [], // runtime JS errors captured from the Staging iframe
    stagingErrorGameId: null,
    bankGameId: null,
    bankTheme: "",
    bankType: "",
    bankCount: 5,
    bankFeedback: "",
    bankSamples: [],
    bankSummary: "",
    bankBusy: false,
    bankDismissedGameId: null,
    studioChat: [],
    studioChatSuggestions: [
      "90s movie trivia quiz",
      "Road trip prompt & vote",
      "Space bubble typing",
      "Taco Night word match",
    ],
    createTemplate: "auto",
    studioDraftConfig: null,
    studioDraftDesc: null,
    adminInvites: [],
    adminUsers: [],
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
    recognition: null,
    listening: false,
  };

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
          authToken: state.authToken || "",
        })
      );
    } catch {}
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
    if (state.authToken) {
      headers["Authorization"] = `Bearer ${state.authToken}`;
    }
    const res = await fetch(url, { ...options, headers });
    const data = await res.json().catch(() => ({}));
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
      showToast("Connection hiccup — check Wi-Fi.", true);
      return null;
    }
  }

  // Capture runtime JS errors posted from the sandboxed Staging preview iframe
  window.addEventListener("message", (event) => {
    const d = event?.data;
    if (!d || d.type !== "chai-runtime-error") return;
    if (state.view !== "custom" || !state.customFrameGame || state.customFrameGame.mode !== "draft") return;
    const gid = state.customFrameGame.id;
    if (state.stagingErrorGameId !== gid) {
      state.stagingErrorGameId = gid;
      state.stagingErrors = [];
    }
    const loc = d.line ? ` (line ${d.line}${d.col ? `:${d.col}` : ""})` : "";
    const msg = `${String(d.message || "Script error")}${loc}`;
    if (!state.stagingErrors.includes(msg) && state.stagingErrors.length < 5) {
      state.stagingErrors.push(msg);
      const errBar = document.getElementById("staging-error-bar");
      if (errBar) {
        errBar.classList.remove("hidden");
        errBar.style.display = "flex";
        const listEl = document.getElementById("staging-error-list");
        if (listEl) {
          listEl.innerHTML = state.stagingErrors.map((x) => `<div>• ${esc(x)}</div>`).join("");
        }
      }
    }
  });

  async function triggerFixStagingBuild(gameId, errorText, userNote) {
    if (!gameId) return;
    const { ok, data } = await apiFetch("/api/studio/fix-build", {
      method: "POST",
      body: JSON.stringify({
        gameId,
        errorMessage: String(errorText || "").slice(0, 600),
        note: String(userNote || "").slice(0, 600),
      }),
    });
    if (!ok) {
      showToast(data.error || "Could not start fix build.", true);
      return false;
    }
    state.selectedStudioGameId = gameId;
    state.customFrameGame = null;
    state.view = "studio";
    state.studioTab = "edit";
    state.studioError = false;
    state.studioSummary = data.summary || "Coding Agent is patching the bug in Staging…";
    state.stagingErrors = [];
    if (Array.isArray(state.editChat)) {
      state.editChat.push({
        role: "assistant",
        text: `Fixing bug in Staging${userNote ? `: "${userNote}"` : ""}. Watch the build progress above — I'll show 🧪 Ready to Test once the patched build is ready.`,
      });
    }
    await loadStudioData();
    render();
    showToast("Fix build started in background!");
    return true;
  }

  async function loadArcadeGames() {
    const { ok, data } = await apiFetch("/api/arcade/games");
    if (ok) {
      state.arcadeGames = data.games || [];
      state.themes = data.themes || {};
      state.rankingDate = data.rankingDate || "";
    }
  }

  let studioPollTimer = null;

  function ensureStudioBuildPolling() {
    const anyBuilding = (state.studioGames || []).some((g) => g.buildStatus === "building");
    if (anyBuilding && !studioPollTimer) {
      studioPollTimer = setInterval(async () => {
        if (!state.user || state.view !== "studio") {
          clearInterval(studioPollTimer);
          studioPollTimer = null;
          return;
        }
        const prevStatuses = Object.fromEntries((state.studioGames || []).map((g) => [g.id, g.buildStatus]));
        await loadStudioData();
        let changed = false;
        for (const g of state.studioGames || []) {
          if (prevStatuses[g.id] === "building" && g.buildStatus !== "building") {
            changed = true;
            if (g.buildStatus === "ready") {
              showToast(`🧪 "${g.title}" is built and ready to test in Staging!`);
              if (state.selectedStudioGameId === g.id) {
                state.studioError = false;
                state.studioSummary = g.buildMessage || "Built into Staging — click Test in Staging!";
              }
            } else if (g.buildStatus === "failed") {
              showToast(g.buildMessage || `Build failed for "${g.title}".`, true);
              if (state.selectedStudioGameId === g.id) {
                state.studioError = true;
                state.studioSummary = g.buildMessage || "Build failed.";
              }
            }
          }
        }
        if (changed || state.studioTab === "edit" || state.studioTab === "dashboard") {
          render();
        }
        if (!(state.studioGames || []).some((g) => g.buildStatus === "building")) {
          clearInterval(studioPollTimer);
          studioPollTimer = null;
        }
      }, 2500);
    } else if (!anyBuilding && studioPollTimer) {
      clearInterval(studioPollTimer);
      studioPollTimer = null;
    }
  }

  async function loadStudioData() {
    if (!state.user) return;
    const { ok, data } = await apiFetch("/api/studio/games");
    if (ok) {
      state.studioGames = data.games || [];
      state.themes = data.themes || state.themes;
      if (!state.selectedStudioGameId || !state.studioGames.some((g) => g.id === state.selectedStudioGameId)) {
        state.selectedStudioGameId = state.studioGames[0]?.id || null;
      }
      ensureStudioBuildPolling();
    }
    if (state.user.role === "admin") {
      const adm = await apiFetch("/api/admin/invites");
      if (adm.ok) {
        state.adminInvites = adm.data.invites || [];
        state.adminUsers = adm.data.users || [];
      }
    }
    const ag = await apiFetch("/api/studio/agent-status");
    if (ag.ok) state.agentStatus = ag.data;
    const fr = await apiFetch("/api/studio/feature-requests");
    if (fr.ok) state.featureRequests = fr.data.requests || [];
  }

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

  // --- Voice Recognition helper (no full re-render so text is never wiped!) ---
  function toggleVoiceInput(targetInputId, buttonId, statusId) {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      showToast("Voice input isn't supported in this browser — try Chrome or Safari, or type your idea!", true);
      return;
    }
    const btn = document.getElementById(buttonId);
    const statusEl = document.getElementById(statusId);
    const inputEl = document.getElementById(targetInputId);

    const setMicUi = (listening, msg = "") => {
      state.listening = listening;
      if (btn) btn.classList.toggle("listening", listening);
      if (statusEl) {
        statusEl.textContent = msg;
        statusEl.classList.toggle("hidden", !msg);
      }
    };

    if (state.listening && state.recognition) {
      try { state.recognition.stop(); } catch {}
      setMicUi(false, "");
      return;
    }

    try {
      const rec = new SpeechRec();
      rec.lang = "en-US";
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      state.recognition = rec;

      const baseText = inputEl && inputEl.value.trim() ? inputEl.value.trim() + " " : "";
      setMicUi(true, "🎤 Listening... speak your game idea or edit now (tap mic again to stop).");

      rec.onresult = (evt) => {
        const transcript = Array.from(evt.results)
          .map((r) => r[0].transcript)
          .join(" ")
          .trim();
        if (inputEl && transcript) {
          inputEl.value = baseText + transcript;
        }
      };
      rec.onerror = (evt) => {
        const err = evt?.error || "";
        const friendly =
          err === "not-allowed" || err === "service-not-allowed"
            ? "Microphone blocked — allow mic access in your browser address bar."
            : err === "no-speech"
            ? "Didn't catch any speech — tap the mic and try again."
            : `Voice error (${err || "unknown"}) — try typing instead.`;
        setMicUi(false, friendly);
        showToast(friendly, true);
      };
      rec.onend = () => {
        if (state.listening) setMicUi(false, "");
      };
      rec.start();
    } catch {
      setMicUi(false, "Could not start microphone — check browser permissions.");
      showToast("Could not start microphone.", true);
    }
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
    const navStudio = document.getElementById("btn-nav-studio");

    if (state.room) {
      roomPill.classList.remove("hidden");
      roomPill.textContent = `${state.room.gameIcon || "🎮"} ${state.room.code}`;
      leaveBtn.classList.remove("hidden");
      navArcade.classList.add("hidden");
      navStudio.classList.add("hidden");
      if (state.room.round > 0) {
        roundPill.classList.remove("hidden");
        roundPill.textContent = `Round ${state.room.round} • First to ${state.room.settings.targetScore}`;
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
      navStudio.classList.remove("hidden");
      navStudio.textContent = state.user ? `Creator Studio (${state.user.role})` : "Creator Studio";
    }
    muteBtn.textContent = state.muted ? "🔇" : "🔊";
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

  function renderShareLinkBlock(room) {
    const joinUrl = buildJoinUrl(room.code);
    const shortUrl = displayJoinUrl(joinUrl);
    const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";
    return `
      <div class="share-link-box">
        <div class="share-link-label">Or invite friends with a direct link</div>
        <button type="button" class="join-url-pill join-url-pill-btn" data-copy-join-link="true" title="Click to copy join link">
          <span class="join-url-text">${esc(shortUrl)}</span>
          <span class="join-url-copy-hint" aria-hidden="true">Copy</span>
        </button>
        <div class="share-link-actions">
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
      showToast(copied ? "Join link copied — send it to friends!" : url);
    };

    document.querySelectorAll("[data-copy-join-link]").forEach((el) => {
      el.addEventListener("click", copyAction);
    });

    document.getElementById("btn-share-link")?.addEventListener("click", async () => {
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
            <p>Host a party game on the TV, join a friend's room with a code or link, or create your own game in minutes.</p>
            <div class="hero-cta-row">
              <button id="btn-hero-host" type="button" class="btn btn-gold btn-sm">🎮 Host a Game</button>
              <button id="btn-hero-create" type="button" class="btn btn-teal btn-sm">✨ Create a Game</button>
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
              const canEdit =
                state.user &&
                (state.user.role === "admin" ||
                  (g.editors || []).map((e) => e.toLowerCase()).includes(state.user.email.toLowerCase()));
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
                    ${canEdit ? `<button class="btn btn-ghost btn-sm" data-edit-game="${esc(g.id)}">Edit</button>` : ""}
                  </div>
                </article>
              `;
            })
            .join("")}
          <article id="card-create-game" class="game-card create-game-card" role="button" tabindex="0" aria-label="Create your own party game">
            <div class="game-card-top">
              <span class="create-icon-pill" aria-hidden="true">✨</span>
              <span class="create-badge">Studio</span>
            </div>
            <h3>Create a New Game</h3>
            <p>Describe your idea, build with AI, test in Staging, and host it live with friends.</p>
            <div class="create-card-steps">
              <span>Describe</span><span>•</span><span>Build</span><span>•</span><span>Test</span><span>•</span><span>Publish</span>
            </div>
            <div class="game-card-actions" style="margin-top:auto;">
              <span class="create-card-cta">Start Creating →</span>
            </div>
          </article>
        </div>
      </section>
    `;
  }

  // --- Views: Creator Studio ---
  function renderStudio() {
    if (!state.user) return renderArcadeHub();
    const activeGame =
      state.studioGames.find((g) => g.id === state.selectedStudioGameId) || state.studioGames[0] || null;
    const isAdmin = state.user.role === "admin";
    const activeInvites = state.adminInvites.filter((i) => !i.revoked && !i.usedBy).length;

    const agentPill = state.agentStatus?.aiEnabled
      ? `<span class="status-pill live">AI Ready</span>`
      : `<span class="status-pill draft">Template Mode</span>`;

    const isEditing = state.studioTab === "edit" && activeGame;
    const header = isEditing
      ? ""
      : `
      <div class="studio-dash-header">
        <div>
          <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
            <h1>Creator Studio</h1>
            ${agentPill}
          </div>
          <div class="studio-dash-sub">
            ${esc(state.user.name)} • ${esc(state.user.role.toUpperCase())}
          </div>
        </div>
        <div class="studio-dash-actions">
          ${state.studioTab !== "dashboard" ? `<button id="btn-tab-dashboard" class="btn btn-ghost btn-sm">← My Games</button>` : ""}
          <button id="btn-open-feature-req" class="btn btn-ghost btn-sm">💡 Request Feature</button>
          <button id="btn-tab-new" class="btn btn-gold btn-sm">+ New Game</button>
          <button id="btn-tab-import" class="btn btn-ghost btn-sm">↑ Import</button>
          ${isAdmin ? `<button id="btn-tab-invites" class="btn btn-ghost btn-sm">Invites (${activeInvites})</button>` : ""}
          <button id="btn-sign-out" class="btn btn-ghost btn-sm">Sign out</button>
        </div>
      </div>
    `;

    let body = "";
    if (state.studioTab === "new") {
      body = renderStudioCreate();
    } else if (state.studioTab === "import") {
      body = renderStudioImport();
    } else if (state.studioTab === "invites" && isAdmin) {
      body = renderAdminInvites();
    } else if (state.studioTab === "edit" && activeGame) {
      body = renderStudioEditor(activeGame);
    } else {
      body = renderStudioDashboard();
    }

    return `<section class="studio-dash">${header}${body}</section>`;
  }

  function renderFeatureRequestModal() {
    const m = state.featureModal;
    if (!m) return "";
    return `
      <div id="feature-req-backdrop" style="position:fixed;inset:0;background:rgba(17,24,39,0.45);z-index:1200;display:flex;align-items:center;justify-content:center;padding:16px;">
        <form id="feature-req-form" class="panel-card" style="width:100%;max-width:480px;background:#fff;border-radius:18px;padding:20px;box-shadow:0 20px 50px rgba(0,0,0,0.18);display:flex;flex-direction:column;gap:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <h2 style="margin:0;font-size:1.1rem;">💡 Request a Feature</h2>
            <button type="button" id="btn-close-feature-req" class="btn btn-ghost btn-sm">✕</button>
          </div>
          <p style="margin:0;font-size:0.84rem;color:var(--text-muted);">Need new game logic, roles, scoring, or a new game idea? Anyone can send a feature request!</p>
          ${m.gameTitle ? `<div class="pill" style="align-self:flex-start;background:#eef2ff;color:#4338ca;border:1px solid #c7d2fe;">Game: ${esc(m.gameTitle)}</div>` : ""}
          ${
            !state.user
              ? `<div>
                   <label class="field-label" for="fr-contact">Your name or email (optional)</label>
                   <input id="fr-contact" class="text-input" type="text" maxlength="100" placeholder="Optional — helps us follow up" value="${esc(m.contact || "")}" />
                 </div>`
              : ""
          }
          <div>
            <label class="field-label" for="fr-category">Category</label>
            <select id="fr-category" class="text-input">
              <option value="game-logic" ${m.category === "game-logic" ? "selected" : ""}>Game Logic &amp; Rules</option>
              <option value="template" ${m.category === "template" ? "selected" : ""}>New Game Template</option>
              <option value="ui" ${m.category === "ui" ? "selected" : ""}>UI / Experience</option>
              <option value="other" ${m.category === "other" ? "selected" : ""}>Other</option>
            </select>
          </div>
          <div>
            <label class="field-label" for="fr-title">Short Title</label>
            <input id="fr-title" class="text-input" type="text" maxlength="120" required placeholder="e.g. Add buzzer &amp; steal rounds to Trivia" value="${esc(m.title || "")}" />
          </div>
          <div>
            <label class="field-label" for="fr-details">What should it do?</label>
            <textarea id="fr-details" class="text-input" rows="4" maxlength="1200" required placeholder="Describe how players interact, scoring, turns, or the capability you need...">${esc(m.details || "")}</textarea>
          </div>
          <div style="display:flex;gap:8px;justify-content:flex-end;">
            <button type="button" id="btn-cancel-feature-req" class="btn btn-ghost btn-sm">Cancel</button>
            <button type="submit" class="btn btn-gold btn-sm">Send Feature Request</button>
          </div>
        </form>
      </div>
    `;
  }

  function openFeatureModal(prefill = {}) {
    state.featureModal = {
      category: prefill.category || "game-logic",
      title: prefill.title || "",
      details: prefill.details || "",
      contact: prefill.contact || "",
      gameId: prefill.gameId || "",
      gameTitle: prefill.gameTitle || "",
    };
    mountGlobalFeatureModal();
  }

  function mountGlobalFeatureModal() {
    document.getElementById("feature-req-backdrop")?.remove();
    const html = renderFeatureRequestModal();
    if (!html) return;
    document.body.insertAdjacentHTML("beforeend", html);
    document.getElementById("btn-close-feature-req")?.addEventListener("click", () => {
      state.featureModal = null;
      document.getElementById("feature-req-backdrop")?.remove();
    });
    document.getElementById("btn-cancel-feature-req")?.addEventListener("click", () => {
      state.featureModal = null;
      document.getElementById("feature-req-backdrop")?.remove();
    });
    document.getElementById("feature-req-backdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "feature-req-backdrop") {
        state.featureModal = null;
        document.getElementById("feature-req-backdrop")?.remove();
      }
    });
    document.getElementById("feature-req-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const title = (document.getElementById("fr-title")?.value || "").trim();
      const details = (document.getElementById("fr-details")?.value || "").trim();
      const category = document.getElementById("fr-category")?.value || "game-logic";
      const contact = (document.getElementById("fr-contact")?.value || "").trim();
      const { ok, data } = await apiFetch("/api/feature-request", {
        method: "POST",
        body: JSON.stringify({
          title,
          details,
          category,
          contact,
          gameId: state.featureModal?.gameId || "",
          gameTitle: state.featureModal?.gameTitle || "",
        }),
      });
      if (!ok) return showToast(data.error || "Could not submit feature request.", true);
      if (state.user) {
        state.featureRequests = [data.request, ...(state.featureRequests || [])];
      }
      state.featureModal = null;
      document.getElementById("feature-req-backdrop")?.remove();
      if (state.view === "studio" && state.user) render();
      showToast("Feature request sent! Thanks for the feedback.");
    });
  }

  function renderStudioDashboard() {
    const games = state.studioGames || [];
    const liveCount = games.filter((g) => g.stage === "live" || (g.published && !g.needsBuild && !g.hasUnpublishedChanges)).length;
    const reviewCount = games.filter((g) => g.stage === "pending_review").length;
    const stagingCount = games.filter((g) => g.stage === "in_staging").length;
    const buildCount = games.filter((g) => g.needsBuild).length;
    const draftCount = games.filter((g) => !g.published).length;
    const totalPlays = games.reduce((sum, g) => sum + (g.plays || 0), 0);

    const stats = `
      <div class="studio-stats-row">
        <div class="stat-tile"><span class="stat-val">${games.length}</span><span class="stat-label">Games</span></div>
        <div class="stat-tile"><span class="stat-val">${liveCount}</span><span class="stat-label">Live</span></div>
        <div class="stat-tile"><span class="stat-val">${reviewCount}</span><span class="stat-label">Needs Review</span></div>
        <div class="stat-tile"><span class="stat-val">${buildCount + stagingCount}</span><span class="stat-label">In Progress</span></div>
      </div>
    `;

    if (games.length === 0) {
      return `
        ${stats}
        <div class="studio-empty">
          <div class="studio-empty-icon">🎮</div>
          <h2>Build your first party game</h2>
          <p>Start with a template or describe an idea—you can edit, playtest, and publish right from the Studio.</p>
          <div style="display:flex; gap:10px; flex-wrap:wrap; justify-content:center; margin-top:6px;">
            <button id="btn-empty-new" class="btn btn-gold btn-lg">+ New Game</button>
            <button id="btn-empty-import" class="btn btn-ghost btn-lg">↑ Import JSON</button>
          </div>
        </div>
      `;
    }

    const filter = state.studioFilter || "all";
    const filters = [
      { id: "all", label: `All (${games.length})` },
      ...(reviewCount ? [{ id: "review", label: `👀 Needs Review (${reviewCount})` }] : []),
      { id: "live", label: `Live (${liveCount})` },
      ...(stagingCount ? [{ id: "staging", label: `Staging (${stagingCount})` }] : []),
      ...(buildCount ? [{ id: "needs_build", label: `Needs Build (${buildCount})` }] : []),
      ...(draftCount ? [{ id: "draft", label: `Drafts (${draftCount})` }] : []),
    ];
    const filtered = games.filter((g) => {
      if (filter === "review") return g.stage === "pending_review";
      if (filter === "live") return g.stage === "live";
      if (filter === "staging") return g.stage === "in_staging";
      if (filter === "needs_build") return Boolean(g.needsBuild);
      if (filter === "draft") return !g.published;
      return true;
    });

    const filterRow = `
      <div class="cs-filter-row">
        ${filters.map((f) => `<button type="button" class="cs-filter-pill ${filter === f.id ? "active" : ""}" data-studio-filter="${f.id}">${esc(f.label)}</button>`).join("")}
      </div>
    `;

    const cards = filtered
      .map((g) => {
        const accent = g.themeColors?.accent || "#4F46E5";
        const isBuilding = g.buildStatus === "building";
        const isFailed = g.buildStatus === "failed";
        const isReview = g.stage === "pending_review";
        const changesReq = g.reviewStatus === "changes_requested" && g.stage === "in_staging";
        const statusCls = isBuilding
          ? "stage-badge-build"
          : isFailed
          ? "edited"
          : isReview
          ? "stage-badge-build"
          : changesReq
          ? "edited"
          : g.needsBuild
          ? "stage-badge-build"
          : g.stage === "in_staging"
          ? "stage-badge-staging"
          : !g.published
          ? "draft"
          : "live";
        const statusText = isBuilding
          ? "⏳ Building…"
          : isFailed
          ? "⚠ Build Failed"
          : isReview
          ? "👀 Needs Review"
          : changesReq
          ? "↩ Changes Requested"
          : g.needsBuild
          ? "Needs Build"
          : g.stage === "in_staging"
          ? g.stagingTested
            ? "🧪 Tested"
            : "🧪 Ready to Test"
          : !g.published
          ? "Draft"
          : `Live v${g.version}`;
        const items = (g.draft?.content?.questions || g.draft?.content?.prompts || g.draft?.content?.words || []).length;
        return `
          <article class="game-card" style="--card-accent:${esc(accent)}">
            <div class="game-card-top">
              <span class="game-icon">${esc(g.icon)}</span>
              <span class="status-pill ${statusCls}">${esc(statusText)}</span>
            </div>
            <h3>${esc(g.title)}</h3>
            <p>${esc(g.tagline)}</p>
            <div class="game-meta-row">
              <span>${esc(templateLabel(g.template))}</span>
              <span>${items} items</span>
              <span>${g.plays || 0} plays</span>
            </div>
            <div class="game-card-actions">
              <button class="btn btn-gold btn-sm" style="flex:1;" data-select-game="${esc(g.id)}">Open Studio</button>
              <button class="btn ${g.stage === "in_staging" ? "btn-teal" : "btn-ghost"} btn-sm" data-studio-preview="${esc(g.id)}">${g.stage === "in_staging" ? "🧪 Test" : "▶ Playtest"}</button>
            </div>
          </article>
        `;
      })
      .join("");

    const reqs = state.featureRequests || [];
    const canManageReqs = state.user?.role === "admin" || state.user?.role === "editor";
    const reqsHtml = reqs.length
      ? `<div class="panel-card" style="margin-top:22px;padding:16px;">
           <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
             <h2 style="margin:0;font-size:1rem;">💡 Feature Requests (${reqs.length})</h2>
             <button type="button" id="btn-dash-feature-req" class="btn btn-ghost btn-sm">+ Request Feature</button>
           </div>
           <div style="display:flex;flex-direction:column;gap:8px;">
             ${reqs
               .slice(0, 12)
               .map(
                 (r) => `
               <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:10px 12px;border:1px solid var(--border);border-radius:12px;background:#fff;">
                 <div style="min-width:0;flex:1;">
                   <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                     <strong style="font-size:0.88rem;color:var(--ink);">${esc(r.title)}</strong>
                     ${r.gameTitle ? `<span class="pill" style="font-size:0.7rem;padding:1px 7px;">${esc(r.gameTitle)}</span>` : ""}
                     <span class="pill" style="font-size:0.7rem;padding:1px 7px;background:${r.status === "done" ? "#ecfdf5" : r.status === "planned" ? "#eff6ff" : "#fef3c7"};color:${r.status === "done" ? "#047857" : r.status === "planned" ? "#1d4ed8" : "#92400e"};">${esc(r.status)}</span>
                   </div>
                   <div style="font-size:0.8rem;color:var(--text-muted);margin-top:3px;">${esc(r.details)}</div>
                   <div style="font-size:0.72rem;color:var(--text-muted);margin-top:3px;">${esc(r.requestedBy)} • ${esc(r.category)}</div>
                 </div>
                 ${
                   canManageReqs
                     ? `<select data-fr-status="${esc(r.id)}" class="text-input" style="width:auto;padding:4px 8px;font-size:0.76rem;">
                          <option value="open" ${r.status === "open" ? "selected" : ""}>Open</option>
                          <option value="planned" ${r.status === "planned" ? "selected" : ""}>Planned</option>
                          <option value="done" ${r.status === "done" ? "selected" : ""}>Done</option>
                          <option value="dismissed" ${r.status === "dismissed" ? "selected" : ""}>Dismissed</option>
                        </select>`
                     : ""
                 }
               </div>
             `
               )
               .join("")}
           </div>
         </div>`
      : "";

    return `${stats}${filterRow}<div class="games-grid">${cards}</div>${reqsHtml}`;
  }

  function renderFinalDefinitionCard(desc, opts = {}) {
    if (!desc) {
      return `
        <div class="final-def-card" style="border-style:dashed; border-color:var(--border-strong);">
          <div class="final-def-eyebrow">Finalized Game Description</div>
          <p style="margin:0; color:var(--text-muted); font-size:0.95rem;">
            Start typing your idea below — even rough, random notes! As we chat, your crisp, finalized game definition and rules will appear right here at the top.
          </p>
        </div>
      `;
    }
    const customFeaturesHtml =
      Array.isArray(desc.customFeatures) && desc.customFeatures.length
        ? `<div style="margin-top:6px; border-top:1px solid var(--border); padding-top:6px;">
             <strong>Custom Updates:</strong>
             <ul style="margin:4px 0 0; padding-left:18px; color:var(--gold);">
               ${desc.customFeatures.map((f) => `<li>${esc(f)}</li>`).join("")}
             </ul>
           </div>`
        : "";
    const specDetailsHtml =
      (Array.isArray(desc.coreLoop) && desc.coreLoop.length) ||
      (Array.isArray(desc.acceptanceCriteria) && desc.acceptanceCriteria.length)
        ? `<details style="margin-top:4px; font-size:0.86rem; color:var(--text-muted);">
             <summary style="cursor:pointer; font-weight:800; color:var(--teal);">
               Design Agent Handoff Spec (${desc.readyForBuild === false ? "Needs details" : "Ready for Builder"})
             </summary>
             <div style="margin-top:8px; display:flex; flex-direction:column; gap:6px; padding:10px 12px; background:var(--surface-inset); border-radius:12px;">
               ${desc.controls ? `<div><strong>Controls:</strong> ${esc(desc.controls)}</div>` : ""}
               ${
                 Array.isArray(desc.coreLoop) && desc.coreLoop.length
                   ? `<div><strong>Core Loop:</strong><ol style="margin:3px 0 0; padding-left:18px;">${desc.coreLoop.map((s) => `<li>${esc(s)}</li>`).join("")}</ol></div>`
                   : ""
               }
               ${
                 Array.isArray(desc.acceptanceCriteria) && desc.acceptanceCriteria.length
                   ? `<div><strong>Acceptance Criteria:</strong><ul style="margin:3px 0 0; padding-left:18px;">${desc.acceptanceCriteria.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>`
                   : ""
               }
             </div>
           </details>`
        : "";
    return `
      <div class="final-def-card">
        <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px;">
          <div style="display:flex; align-items:center; gap:12px; min-width:0; flex:1;">
            <span style="font-size:2.3rem; line-height:1;">${esc(desc.icon || "🎮")}</span>
            <div style="min-width:0;">
              <div class="final-def-eyebrow">Finalized Game Description${opts.statusText ? ` • ${esc(opts.statusText)}` : ""}</div>
              <h2 style="margin:2px 0 2px; font-family:var(--font-display); font-size:clamp(1.35rem,3vw,1.85rem);">${esc(desc.title)}</h2>
              <p style="margin:0; color:var(--text-muted); font-size:0.94rem;">${esc(desc.tagline)}</p>
            </div>
          </div>
          ${opts.actionsHtml || ""}
        </div>
        <div class="final-def-rules">
          <div><strong>How to play:</strong> ${esc(desc.rules)}</div>
          <div style="margin-top:4px;"><strong>Winning:</strong> ${esc(desc.winRule)}</div>
          ${customFeaturesHtml}
        </div>
        <div class="final-def-meta">
          <span class="meta-pill">${esc(desc.style)}</span>
          <span class="meta-pill">⏱ ${esc(desc.timerText)}</span>
          <span class="meta-pill">👥 ${esc(desc.playersText)}</span>
          <span class="meta-pill">📦 ${esc(desc.contentLabel)}</span>
          <span class="meta-pill">🎨 ${esc(desc.theme)}</span>
          ${desc.readyForBuild === false ? `<span class="meta-pill" style="border-color:var(--coral-border); background:var(--coral-soft); color:var(--coral-deep);">Needs details</span>` : `<span class="meta-pill" style="border-color:var(--success-border); background:var(--success-soft); color:var(--success);">✓ Ready to Build</span>`}
        </div>
        ${specDetailsHtml}
      </div>
    `;
  }

  function renderStudioCreate() {
    const picked = state.createTemplate || "auto";
    const options = [
      { id: "auto", icon: "✨", title: "Auto" },
      { id: "trivia", icon: "🎯", title: "Trivia" },
      { id: "prompt-vote", icon: "🎭", title: "Prompt & Vote" },
      { id: "blank-slate", icon: "🧠", title: "Word Match" },
      { id: "bubble-pop", icon: "🫧", title: "Bubble Typing" },
    ];
    const suggHtml = (state.studioChatSuggestions || [])
      .map((s) => `<button type="button" class="prompt-chip" data-chat-suggest="${esc(s)}" ${state.studioBusy ? "disabled" : ""}>${esc(s)}</button>`)
      .join("");

    const desc = state.studioDraftDesc;

    // State 1: No draft yet — single focused, distraction-free creator prompt screen
    if (!desc && (state.studioChat || []).length === 0) {
      return `
        <div class="cs-create-focus">
          <div class="cs-create-head">
            <h2>What game should we build?</h2>
            <p>Describe your idea in one sentence.</p>
          </div>

          <form id="studio-create-form" class="cs-create-box">
            <input
              id="create-instruction-input"
              class="cs-create-input"
              type="text"
              placeholder="e.g. Dinosaur trivia quiz for kids, 15s rounds…"
              ${state.studioBusy ? "disabled" : ""}
              required
            />
            <button type="submit" class="btn btn-gold" ${state.studioBusy ? "disabled" : ""}>
              ${state.studioBusy ? "Drafting…" : "Draft Game →"}
            </button>
          </form>

          <div class="cs-create-group">
            <span class="cs-create-label">Try an example</span>
            <div class="chip-row" style="justify-content:center;">${suggHtml}</div>
          </div>

          <div class="cs-create-divider"></div>

          <div class="cs-create-group">
            <span class="cs-create-label">Style (optional)</span>
            <div class="cs-filter-row" style="justify-content:center;">
              ${options
                .map(
                  (o) => `<button type="button" class="cs-filter-pill ${picked === o.id ? "active" : ""}" data-pick-template="${o.id}">${o.icon} ${o.title}</button>`
                )
                .join("")}
            </div>
            ${
              picked !== "auto"
                ? `<button type="button" id="btn-quick-start-template" class="btn btn-ghost btn-sm" style="margin-top:6px;" ${state.studioBusy ? "disabled" : ""}>Skip chat — start blank ${esc(templateLabel(picked))} →</button>`
                : ""
            }
          </div>
        </div>
      `;
    }

    // State 2: Conversation / draft active — clean 2-column Live Blueprint + Refine Chat
    const chatHtml = (state.studioChat || [])
      .map((m) => `<div class="cs-msg ${m.role === "user" ? "user" : "assistant"}">${esc(m.text)}</div>`)
      .join("");

    const createRepoBlock = desc && desc.template !== "custom-code"
      ? (() => {
          const rp = desc.repositoryPlan;
          if (rp && Array.isArray(rp.themes) && rp.themes.length) {
            return `
              <div class="desc-block" style="border-color:rgba(79,70,229,0.3);">
                <div class="desc-block-label" style="color:var(--primary, #4f46e5);">Repository</div>
                <div><strong>${Number(rp.targetCount || 15)} items</strong> • ${esc(rp.questionType || "Fun Facts")}</div>
                <div style="font-size:0.78rem; color:var(--text-muted); margin-top:2px;">Themes: ${esc(rp.themes.join(", "))} • Ready to build</div>
              </div>
            `;
          }
          return `
            <div class="desc-block">
              <div class="desc-block-label">Repository</div>
              <div style="font-size:0.84rem; color:var(--text-muted);">${esc(desc.contentLabel || "Starter items")} • Tell chat your themes, question type &amp; count to plan a full repository.</div>
            </div>
          `;
        })()
      : "";

    const blueprintPanel = desc
      ? `
        <aside class="cs-blueprint">
          <div class="cs-bp-head">
            <span class="cs-bp-icon">${esc(desc.icon || "🎮")}</span>
            <div style="min-width:0;">
              <h2 class="cs-bp-title">${esc(desc.title)}</h2>
              <p class="cs-bp-tag">${esc(desc.tagline)}</p>
            </div>
          </div>
          <div class="desc-block">
            <div class="desc-block-label">How to Play</div>
            <div>${esc(desc.rules)}</div>
            <div style="margin-top:4px; color:var(--gold); font-weight:700;">${esc(desc.winRule)}</div>
          </div>
          ${createRepoBlock}
          <div class="cs-bp-stats">
            <div class="cs-bp-stat"><span>Style</span><strong>${esc(desc.style)}</strong></div>
            <div class="cs-bp-stat"><span>Timer</span><strong>${esc(desc.timerText)}</strong></div>
            <div class="cs-bp-stat"><span>Players</span><strong>${esc(desc.playersText)}</strong></div>
            <div class="cs-bp-stat"><span>Content</span><strong>${esc(desc.contentLabel)}</strong></div>
          </div>
          <div style="display:flex; flex-direction:column; gap:8px; margin-top:4px;">
            <button type="button" id="btn-save-draft-only" class="btn btn-gold" ${state.studioBusy ? "disabled" : ""}>Confirm &amp; Continue to Build →</button>
          </div>
        </aside>
      `
      : `
        <aside class="cs-blueprint">
          <div class="cs-bp-head">
            <span class="cs-bp-icon">✨</span>
            <div>
              <h2 class="cs-bp-title">Drafting…</h2>
              <p class="cs-bp-tag">Answer the quick question on the right to finish your blueprint.</p>
            </div>
          </div>
        </aside>
      `;

    return `
      <div class="cs-split">
        ${blueprintPanel}
        <section class="cs-workspace">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
            <strong style="font-size:1rem;">${desc ? "Refine Your Blueprint" : "One Quick Question"}</strong>
            <button type="button" id="btn-chat-reset" class="btn btn-ghost btn-sm" ${state.studioBusy ? "disabled" : ""}>↺ Start Over</button>
          </div>

          <div id="studio-chat-log" class="cs-chat-log">
            ${chatHtml}
            ${state.studioBusy ? `<div class="cs-msg assistant" style="opacity:0.7;">Thinking…</div>` : ""}
          </div>

          ${suggHtml ? `<div class="chip-row">${suggHtml}</div>` : ""}

          <form id="studio-create-form" class="cs-composer">
            <input
              id="create-instruction-input"
              class="text-input"
              type="text"
              placeholder="${desc ? "Tweak title, rules, timer, or theme…" : "Reply here…"}"
              ${state.studioBusy ? "disabled" : ""}
              required
            />
            <button type="submit" class="btn btn-gold" ${state.studioBusy ? "disabled" : ""}>${state.studioBusy ? "…" : "Send"}</button>
          </form>
        </section>
      </div>
    `;
  }

  function renderStudioImport() {
    const sample = JSON.stringify(
      {
        title: "Road Trip Match",
        tagline: "Fill in the blank for our favorite road trip snacks and stops.",
        icon: "🚗",
        template: "blank-slate",
        theme: "ocean",
        minPlayers: 2,
        maxPlayers: 12,
        settings: { targetScore: 15, timerSeconds: 30 },
        content: {
          prompts: [
            { id: "rt-1", blank: "before", word: "STOP", text: "____ STOP" },
            { id: "rt-2", blank: "after", word: "GAS", text: "GAS ____" },
            { id: "rt-3", blank: "before", word: "SNACK", text: "____ SNACK" },
          ],
        },
      },
      null,
      2
    );

    return `
      <div class="panel-card">
        <h2>↑ Import an Existing Game Pack</h2>
        <p>Already built a game or deck? Paste its JSON manifest below to bring it straight into the arcade as an editable draft.</p>
        <form id="studio-import-form" style="display:flex; flex-direction:column; gap:12px;">
          <textarea id="import-json-input" class="custom-prompts-area" style="min-height:260px; font-family:ui-monospace,monospace; font-size:0.86rem;">${esc(sample)}</textarea>
          <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
            <label class="checkbox-row">
              <input id="import-publish-now" type="checkbox" checked />
              <span>Publish immediately to the arcade</span>
            </label>
            <button type="submit" class="btn btn-teal">Import Game</button>
          </div>
        </form>
      </div>
    `;
  }

  function ensureEditorDraft(game) {
    if (!state.editorDraft || state.editorDraft.id !== game.id) {
      state.editorDraft = JSON.parse(JSON.stringify(game.draft));
    }
    return state.editorDraft;
  }

  function renderEditorContentForm(ed) {
    const tmpl = ed.template || "blank-slate";
    if (tmpl === "blank-slate") {
      const prompts = ed.content?.prompts || [];
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <strong>Cue Cards (${prompts.length})</strong>
          <button type="button" id="btn-add-content-item" class="btn btn-teal btn-sm">+ Add Cue Card</button>
        </div>
        <div class="studio-item-list">
          ${prompts.length === 0 ? `<p style="color:var(--text-muted); margin:0;">No cue cards yet. Click "+ Add Cue Card" to create one.</p>` : ""}
          ${prompts
            .map(
              (p, idx) => `
              <div class="studio-item-row" data-item-index="${idx}">
                <div class="studio-item-head">
                  <span>Card #${idx + 1}</span>
                  <button type="button" class="btn btn-ghost btn-sm" style="min-height:28px; padding:2px 8px;" data-remove-item="${idx}">Remove</button>
                </div>
                <div style="display:flex; gap:8px; flex-wrap:wrap;">
                  <select class="text-input" style="max-width:165px; min-height:40px;" data-item-blank="${idx}">
                    <option value="before" ${p.blank === "before" ? "selected" : ""}>____ BEFORE word</option>
                    <option value="after" ${p.blank === "after" ? "selected" : ""}>word AFTER ____</option>
                  </select>
                  <input class="text-input" style="flex:1; min-width:150px; min-height:40px;" type="text" value="${esc(p.word || (p.text || "").replace(/____/g, "").trim())}" placeholder="WORD" data-item-word="${idx}" />
                </div>
              </div>`
            )
            .join("")}
        </div>
      `;
    }
    if (tmpl === "prompt-vote") {
      const prompts = ed.content?.prompts || [];
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <strong>Prompts (${prompts.length})</strong>
          <button type="button" id="btn-add-content-item" class="btn btn-teal btn-sm">+ Add Prompt</button>
        </div>
        <div class="studio-item-list">
          ${prompts.length === 0 ? `<p style="color:var(--text-muted); margin:0;">No prompts yet. Click "+ Add Prompt" to create one.</p>` : ""}
          ${prompts
            .map(
              (p, idx) => `
              <div class="studio-item-row" data-item-index="${idx}">
                <div class="studio-item-head">
                  <span>Prompt #${idx + 1}</span>
                  <button type="button" class="btn btn-ghost btn-sm" style="min-height:28px; padding:2px 8px;" data-remove-item="${idx}">Remove</button>
                </div>
                <input class="text-input" style="min-height:40px;" type="text" value="${esc(p.text || "")}" placeholder="Funny prompt..." data-item-text="${idx}" />
              </div>`
            )
            .join("")}
        </div>
      `;
    }
    if (tmpl === "trivia") {
      const questions = ed.content?.questions || [];
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <strong>Trivia Questions (${questions.length})</strong>
          <button type="button" id="btn-add-content-item" class="btn btn-teal btn-sm">+ Add Question</button>
        </div>
        <div class="studio-item-list">
          ${questions.length === 0 ? `<p style="color:var(--text-muted); margin:0;">No questions yet. Click "+ Add Question" to add one.</p>` : ""}
          ${questions
            .map(
              (q, idx) => `
              <div class="studio-item-row" data-item-index="${idx}">
                <div class="studio-item-head">
                  <span>Question #${idx + 1}</span>
                  <button type="button" class="btn btn-ghost btn-sm" style="min-height:28px; padding:2px 8px;" data-remove-item="${idx}">Remove</button>
                </div>
                <input class="text-input" style="min-height:40px;" type="text" value="${esc(q.text || "")}" placeholder="Question text..." data-item-text="${idx}" />
                <div class="studio-form-grid">
                  ${[0, 1, 2, 3]
                    .map(
                      (oi) => `
                      <input class="text-input" style="min-height:38px; font-size:0.88rem;" type="text" value="${esc((q.options || [])[oi] || "")}" placeholder="Choice ${"ABCD"[oi]}" data-item-opt="${idx}:${oi}" />`
                    )
                    .join("")}
                </div>
                <label style="display:flex; align-items:center; gap:8px; font-size:0.84rem; color:var(--text-muted);">
                  <span>Correct Answer:</span>
                  <select class="text-input" style="max-width:120px; min-height:36px; font-size:0.86rem;" data-item-ans="${idx}">
                    ${[0, 1, 2, 3]
                      .map((oi) => `<option value="${oi}" ${Number(q.answerIndex) === oi ? "selected" : ""}>${"ABCD"[oi]}</option>`)
                      .join("")}
                  </select>
                </label>
                ${
                  ed.settings?.audioMode || q.audioUrl
                    ? `<div style="margin-top:6px;padding:8px 10px;border-radius:10px;background:#f8fafc;border:1px solid var(--border);display:flex;flex-direction:column;gap:6px;">
                         ${
                           q.audioUrl
                             ? `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:0.8rem;">
                                  <span style="font-weight:700;color:#4f46e5;">🎵 ${esc(q.songTitle || "Song clip")}${q.artistName ? ` — ${esc(q.artistName)}` : ""}</span>
                                  <button type="button" class="btn btn-ghost btn-sm" data-itunes-preview="${esc(q.audioUrl)}" style="padding:2px 8px;font-size:0.74rem;">▶ Preview</button>
                                  <button type="button" class="btn btn-ghost btn-sm" data-itunes-clear="${idx}" style="padding:2px 8px;font-size:0.74rem;">✕ Remove</button>
                                </div>`
                             : `<div style="font-size:0.76rem;color:var(--text-muted);">No song clip attached yet — search iTunes below:</div>`
                         }
                         <div style="display:flex;gap:6px;flex-wrap:wrap;">
                           <input class="text-input" style="flex:1;min-width:160px;min-height:34px;font-size:0.82rem;" type="text" placeholder="Search song or movie (e.g. Let It Go Frozen)" data-itunes-input="${idx}" />
                           <button type="button" class="btn btn-teal btn-sm" data-itunes-search="${idx}" style="padding:4px 10px;font-size:0.78rem;">🔍 Find Clip</button>
                         </div>
                         <div data-itunes-results="${idx}" style="display:flex;flex-direction:column;gap:4px;"></div>
                       </div>`
                    : ""
                }
              </div>`
            )
            .join("")}
        </div>
      `;
    }
    if (tmpl === "bubble-pop") {
      const words = ed.content?.words || [];
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
          <strong>Bubble Words (${words.length})</strong>
          <span style="font-size:0.8rem; color:var(--text-muted);">Comma or newline separated</span>
        </div>
        <textarea id="ed-bubble-words" class="custom-prompts-area" style="min-height:160px; font-family:ui-monospace,monospace;">${esc(words.join("\n"))}</textarea>
      `;
    }
    if (tmpl === "starshot") {
      const questions = ed.content?.questions || [];
      return `
        <div class="rule-tip" style="margin:0;">
          <strong>Shooting Stars Launch Bank:</strong> ${questions.length} multi-answer prompts with 6 space altitude tiers (Liftoff → Supernova!) and automatic spelling correction.
        </div>
      `;
    }
    const hasCode = Boolean(ed.content && ed.content.gameHtml);
    return `
      <div class="rule-tip" style="margin:0;">
        <strong>Custom AI-Built Game:</strong> ${hasCode ? "HTML bundle is built and ready to playtest." : "No HTML bundle built yet — click Build with AI Agent above."}
        After updating title, tagline, or rules here, click <strong>Rebuild with AI Agent</strong> to regenerate the game code.
      </div>
    `;
  }

  function renderStudioEditor(game) {
    const draft = game.draft;
    const itemCount =
      (draft.content?.questions || draft.content?.prompts || draft.content?.words || []).length;
    const sampleItem =
      draft.template === "trivia"
        ? draft.content?.questions?.[0]
        : draft.template === "bubble-pop"
        ? draft.content?.words?.[0]
        : draft.content?.prompts?.[0];
    const savedDesc = game.description || {
      title: draft.title,
      icon: draft.icon,
      tagline: draft.tagline,
      style: templateLabel(draft.template),
      template: draft.template,
      theme: draft.theme,
      rules: draft.tagline,
      winRule: `First to ${draft.settings?.targetScore || 25}`,
      timerText: draft.settings?.timerSeconds ? `${draft.settings.timerSeconds}s per round` : "No timer",
      playersText: `${draft.minPlayers || 2}–${draft.maxPlayers || 16} players`,
      contentLabel: `${itemCount} items`,
    };

    const hasProposal = Boolean(state.editProposal && state.editProposal.hasChanges && state.editProposal.description);
    const showingProposed = hasProposal && state.bpView !== "current";
    const bpDesc = showingProposed ? state.editProposal.description : savedDesc;
    const bpDraft = showingProposed ? (state.editProposal.config || draft) : draft;

    const hasCode = Boolean(draft.content && draft.content.gameHtml);
    const needsBuild = Boolean(game.needsBuild);
    const inStaging = game.stage === "in_staging";
    const isLiveSync = game.stage === "live";
    const verif =
      (state.lastVerification && state.lastVerification.gameId === game.id ? state.lastVerification : null) ||
      game.lastVerification ||
      null;
    const stagingTested = Boolean(game.stagingTested);
    const canPublish = !needsBuild && (inStaging || !game.published);

    // Initialize edit chat for this game cleanly
    if (state.editChatGameId !== game.id) {
      state.editChatGameId = game.id;
      state.editChat = [
        {
          role: "assistant",
          text: `Tell me what you'd like to change in "${draft.title}". You'll see the complete updated description on the left before saving.`,
        },
      ];
      state.editProposal = null;
      state.bpView = "proposed";
    }

    const canPublishRole = state.user?.role === "editor" || state.user?.role === "admin";
    const isPendingReview = game.stage === "pending_review";
    const changesRequested = game.reviewStatus === "changes_requested" && Boolean(game.reviewNote);
    const inStagingOrReview = inStaging || isPendingReview;
    const isServerBuilding = game.buildStatus === "building" || state.buildActive;
    const isBuildFailed = game.buildStatus === "failed";
    const stagePill = isServerBuilding
      ? `<span class="status-pill stage-badge-build">⏳ Building…</span>`
      : isBuildFailed
      ? `<span class="status-pill edited">⚠ Build Failed</span>`
      : needsBuild
      ? `<span class="status-pill stage-badge-build">Needs Build</span>`
      : isPendingReview
      ? `<span class="status-pill stage-badge-build">👀 Awaiting Editor Review</span>`
      : changesRequested && inStaging
      ? `<span class="status-pill edited">↩ Changes Requested</span>`
      : inStaging
      ? `<span class="status-pill stage-badge-staging">${stagingTested ? "🧪 Staging • Tested" : "🧪 Ready to Test"}</span>`
      : `<span class="status-pill live">Live v${game.version}</span>`;

    // Single clear primary action matched to current stage AND role (Author vs Editor)
    let topActions = "";
    if (isServerBuilding) {
      topActions = `
        <button id="btn-cancel-build" class="btn btn-coral btn-sm">✕ Cancel Build</button>
        <button id="btn-build-with-agent" class="btn btn-gold btn-sm" disabled>⏳ Building…</button>
      `;
    } else if (needsBuild) {
      topActions = `
        ${game.published ? `<button id="btn-discard-draft" class="btn btn-ghost btn-sm">Discard</button>` : ""}
        <button id="btn-build-with-agent" class="btn btn-gold btn-sm" ${state.studioBusy ? "disabled" : ""}>⚡ Build Game</button>
      `;
    } else if (inStagingOrReview || !game.published) {
      const discardBtn = game.published ? `<button id="btn-discard-draft" class="btn btn-ghost btn-sm" ${state.studioBusy ? "disabled" : ""}>↺ Discard</button>` : "";
      if (canPublishRole) {
        topActions = `
          ${discardBtn}
          ${isPendingReview ? `<button id="btn-request-changes" class="btn btn-ghost btn-sm" ${state.studioBusy ? "disabled" : ""}>↩ Request Changes</button>` : ""}
          <button id="btn-preview-draft" class="btn ${stagingTested ? "btn-ghost" : "btn-teal"} btn-sm">🧪 ${stagingTested ? "Test Again" : "Test in Staging"}</button>
          <button id="btn-publish-game" class="btn ${stagingTested ? "btn-gold" : "btn-ghost"} btn-sm" ${stagingTested && !state.studioBusy ? "" : "disabled"} title="${stagingTested ? "Publish tested Staging version live" : "Test in Staging before publishing live"}">
            ${stagingTested ? "🚀 Publish Live" : "Publish (Test first)"}
          </button>
        `;
      } else {
        topActions = `
          ${discardBtn}
          <button id="btn-preview-draft" class="btn ${stagingTested ? "btn-ghost" : "btn-teal"} btn-sm">🧪 ${stagingTested ? "Test Again" : "Test in Staging"}</button>
          ${
            isPendingReview
              ? `<button class="btn btn-ghost btn-sm" disabled>👀 In Review</button>`
              : `<button id="btn-submit-review" class="btn ${stagingTested ? "btn-gold" : "btn-ghost"} btn-sm" ${stagingTested && !state.studioBusy ? "" : "disabled"} title="${stagingTested ? "Send to Editor to review and publish" : "Test in Staging before submitting for review"}">📨 Submit for Review</button>`
          }
        `;
      }
    } else {
      topActions = `
        <button id="btn-preview-draft" class="btn btn-ghost btn-sm">▶ Preview</button>
        <button id="btn-build-with-agent" class="btn btn-ghost btn-sm" disabled title="No description updates yet">Build Up to Date</button>
      `;
    }

    const topBar = `
      <div class="cs-bar">
        <div class="cs-bar-left">
          <button id="btn-tab-dashboard" class="btn btn-ghost btn-sm">← My Games</button>
          <span class="cs-bar-title">${esc(draft.icon || "🎮")} ${esc(draft.title)}</span>
          ${stagePill}
        </div>
        <div class="cs-bar-actions">${topActions}</div>
      </div>
    `;

    const s1 = hasProposal ? "active" : "done";
    const s2 = needsBuild ? "active" : "done";
    const s3 = inStaging ? (stagingTested ? "done" : "active") : isLiveSync ? "done" : "";
    const s4 = isLiveSync ? "done" : canPublish && stagingTested ? "active" : "";
    const progressStrip = `
      <div class="cs-progress">
        <div class="cs-prog-step ${s1}"><span class="cs-prog-num">1</span><span>Describe</span></div>
        <div class="cs-prog-step ${s2}"><span class="cs-prog-num">2</span><span>Build${needsBuild ? " ●" : ""}</span></div>
        <div class="cs-prog-step ${s3}"><span class="cs-prog-num">3</span><span>Test in Staging</span></div>
        <div class="cs-prog-step ${s4}"><span class="cs-prog-num">4</span><span>Publish Live</span></div>
      </div>
    `;

    // Left sticky blueprint — shows FULL PROPOSED description when a proposal is open!
    const bpSample =
      bpDraft.template === "trivia"
        ? bpDraft.content?.questions?.[0]
        : bpDraft.template === "bubble-pop"
        ? bpDraft.content?.words?.[0]
        : bpDraft.content?.prompts?.[0];
    const bpItemsCount =
      (bpDraft.content?.questions || bpDraft.content?.prompts || bpDraft.content?.words || []).length;
    const bpFeatures = Array.isArray(bpDesc.customFeatures) && bpDesc.customFeatures.length
      ? `<div class="desc-block" style="border-color:var(--gold-border); background:var(--gold-soft);">
           <div class="desc-block-label" style="color:var(--gold-deep);">Custom Twists</div>
           <ul style="margin:0; padding-left:16px; color:var(--ink); font-size:0.84rem;">
             ${bpDesc.customFeatures.map((f) => `<li>${esc(f)}</li>`).join("")}
           </ul>
         </div>`
      : "";

    const bpRepoPlan = bpDraft.template !== "custom-code"
      ? (() => {
          const rp = bpDesc.repositoryPlan;
          if (rp && rp.status === "pending") {
            const detail = rp.description || (rp.themes || []).join(", ");
            return `<div class="desc-block" style="border-color:rgba(79,70,229,0.35);">
                 <div class="desc-block-label" style="color:var(--primary, #4f46e5);">Repository • Pending Build</div>
                 <div style="font-size:0.84rem;"><strong>${Number(rp.targetCount || 15)} items</strong> — ${esc(detail)}</div>
                 <div style="font-size:0.76rem; color:var(--text-muted); margin-top:2px;">Built with Flash-Lite on Build Game</div>
               </div>`;
          }
          if (rp && rp.status === "built") {
            const detail = rp.description || (rp.themes || []).join(", ");
            return `<div class="desc-block">
                 <div class="desc-block-label">Repository • Built</div>
                 <div style="font-size:0.84rem;"><strong>${bpItemsCount} items</strong> — ${esc(detail)}</div>
                 <div style="font-size:0.76rem; color:var(--text-muted); margin-top:2px;">Edit items anytime in <strong>Edit Content</strong></div>
               </div>`;
          }
          return `<div class="desc-block">
               <div class="desc-block-label">Repository</div>
               <div style="font-size:0.84rem;"><strong>${bpItemsCount} items</strong> • Edit manually in <strong>Edit Content</strong> or describe a custom repository in chat.</div>
             </div>`;
        })()
      : "";

    const bpPreviewMini =
      bpDraft.template === "blank-slate"
        ? `<div class="desc-block"><div class="desc-block-label">Sample Card</div><strong style="font-size:1rem;">${esc(bpSample?.text || "____ PARTY")}</strong></div>`
        : bpDraft.template === "bubble-pop"
        ? `<div class="desc-block"><div class="desc-block-label">Sample Bubble</div><strong style="font-size:1rem;">🫧 ${esc(bpSample || "ROCKET")}</strong> <span style="color:var(--text-muted); font-size:0.78rem;">(${esc(bpDraft.settings?.bubbleColorMode || "ocean")})</span></div>`
        : bpDraft.template === "custom-code"
        ? `<div class="desc-block"><div class="desc-block-label">Custom Build</div><strong>${hasCode ? "HTML5 bundle ready" : "Will generate HTML5 game on Build"}</strong></div>`
        : `<div class="desc-block"><div class="desc-block-label">Sample Prompt</div><div style="font-size:0.86rem;">${esc(bpSample?.text || "Sample question")}</div></div>`;

    const verifStrip = verif && Array.isArray(verif.checks)
      ? `<div class="cs-verif-strip ${verif.ok ? "" : "warn"}">
           <strong style="color:${verif.ok ? "var(--success)" : "var(--coral-deep)"};">${verif.ok ? "✓" : "⚠"} Verification: ${verif.passed}/${verif.total} checks passed</strong>
           ${verif.checks.map((c) => `<div><span style="color:${c.ok ? "var(--success)" : "var(--coral)"}; font-weight:800;">${c.ok ? "✓" : "✕"}</span> ${esc(c.name)}</div>`).join("")}
           ${inStaging && !stagingTested ? `<button type="button" id="btn-mark-tested" class="btn btn-teal btn-sm" style="margin-top:4px; min-height:32px;">✓ Mark Staging Validated</button>` : ""}
         </div>`
      : "";

    const blueprintToggle = hasProposal
      ? `<div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; padding-bottom:8px; border-bottom:1px solid var(--gold-border);">
           <span class="status-pill stage-badge-build">${showingProposed ? "Previewing New Description" : "Viewing Current Saved"}</span>
           <div class="cs-tabs" style="padding:2px;">
             <button type="button" class="cs-tab ${showingProposed ? "active" : ""}" data-bp-view="proposed" style="padding:4px 10px; font-size:0.75rem;">New</button>
             <button type="button" class="cs-tab ${!showingProposed ? "active" : ""}" data-bp-view="current" style="padding:4px 10px; font-size:0.75rem;">Current</button>
           </div>
         </div>`
      : "";

    const blueprint = `
      <aside class="cs-blueprint" ${showingProposed ? 'style="border-color:var(--gold);"' : ""}>
        ${blueprintToggle}
        <div class="cs-bp-head">
          <span class="cs-bp-icon">${esc(bpDesc.icon || "🎮")}</span>
          <div style="min-width:0;">
            <h2 class="cs-bp-title">${esc(bpDesc.title)}</h2>
            <p class="cs-bp-tag">${esc(bpDesc.tagline)}</p>
          </div>
        </div>
        <div class="desc-block">
          <div class="desc-block-label">Rules &amp; Winning</div>
          <div>${esc(bpDesc.rules)}</div>
          <div style="margin-top:4px; color:var(--gold); font-weight:700;">${esc(bpDesc.winRule)}</div>
        </div>
        <div class="cs-bp-stats">
          <div class="cs-bp-stat"><span>Timer</span><strong>${esc(bpDesc.timerText)}</strong></div>
          <div class="cs-bp-stat"><span>Players</span><strong>${esc(bpDesc.playersText)}</strong></div>
          <div class="cs-bp-stat"><span>Content</span><strong>${bpItemsCount} items</strong></div>
          <div class="cs-bp-stat"><span>Build Mode</span><strong>${bpDesc.buildMode === "custom-code" ? "Custom AI HTML5" : "Native Multiplayer"}</strong></div>
        </div>
        ${bpFeatures}
        ${
          Array.isArray(bpDesc.unsupportedRules) && bpDesc.unsupportedRules.length
            ? `<div style="background:#fffbeb;border:1.5px solid #fcd34d;border-radius:12px;padding:10px 12px;font-size:0.8rem;color:#92400e;display:flex;flex-direction:column;gap:6px;">
                 <div><strong>Heads up:</strong> Native multiplayer mode doesn't yet support: <strong>${esc(bpDesc.unsupportedRules.join(", "))}</strong>.</div>
                 <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                   <button type="button" id="btn-request-unsupported" class="btn btn-sm" style="background:#d97706;color:#fff;padding:4px 10px;font-size:0.75rem;">💡 Request This Feature</button>
                   <span style="font-size:0.74rem;color:#b45309;">Or switch Build Mode to Custom AI HTML5 for single-screen play.</span>
                 </div>
               </div>`
            : ""
        }
        ${bpRepoPlan}
        ${bpPreviewMini}
        <details style="font-size:0.8rem; color:var(--text-muted);">
          <summary style="cursor:pointer; font-weight:800; color:var(--teal);">Controls &amp; Checklist</summary>
          <div style="margin-top:6px; display:flex; flex-direction:column; gap:5px;">
            ${bpDesc.controls ? `<div><strong>Controls:</strong> ${esc(bpDesc.controls)}</div>` : ""}
            ${Array.isArray(bpDesc.acceptanceCriteria) ? `<ul style="margin:2px 0 0; padding-left:16px;">${bpDesc.acceptanceCriteria.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
          </div>
        </details>
        ${verifStrip}
      </aside>
    `;

    // Right tabbed workspace — clean 3 tabs (Repository Plan lives right inside Design Chat!)
    const tab = state.editorTab === "bank" ? "quick" : (state.editorTab || "quick");
    const showRepoStep = draft.template !== "custom-code";
    const tabs = `
      <div class="cs-tabs">
        <button type="button" class="cs-tab ${tab === "quick" ? "active" : ""}" data-editor-tab="quick">Design Chat${hasProposal ? " ●" : ""}</button>
        <button type="button" class="cs-tab ${tab === "details" ? "active" : ""}" data-editor-tab="details">Edit Content</button>
        <button type="button" class="cs-tab ${tab === "team" ? "active" : ""}" data-editor-tab="team">Settings</button>
      </div>
    `;

    const buildInlineRepoCard = () => {
      if (!showRepoStep || hasProposal) return "";
      if (!needsBuild && state.bankSamples.length === 0) return "";
      if (state.bankDismissedGameId === game.id) return "";
      if (draft.repositoryPlan?.status === "pending" && state.bankSamples.length === 0) return "";

      if (state.bankGameId !== game.id) {
        state.bankGameId = game.id;
        state.bankTheme = "";
        state.bankType = "";
        state.bankFeedback = "";
        state.bankSamples = [];
        state.bankSummary = "";
        state.bankCount = 15;
      }
      const bankMeta =
        draft.template === "trivia"
          ? {
              noun: "Questions",
              types: ["Multiple Choice Fun Facts", "True / False", "Who Am I? Riddles", "Easy (Ages 6–8)", "Mixed Difficulty"],
              themes: ["Space", "Animals", "Science", "World Geography", "Sports", "History"],
            }
          : draft.template === "bubble-pop"
          ? {
              noun: "Words",
              types: ["Easy Words (3–5 letters)", "Medium Words (6–8 letters)", "Challenge Words (9+ letters)", "Mixed Spelling Words"],
              themes: ["Space", "Animals", "Ocean", "Foods", "Nature", "Adventure"],
            }
          : draft.template === "blank-slate"
          ? {
              noun: "Cue Cards",
              types: ["Everyday Phrases", "School & Kids", "Outdoor & Summer", "Animals & Nature", "Silly & Fun"],
              themes: ["Summer", "Animals", "Sports", "Food", "Family Night", "School"],
            }
          : {
              noun: "Prompts",
              types: ["Silly Scenarios", "Would You Rather", "Invent a Name", "Funny Advice", "Imagination Prompts"],
              themes: ["Animals", "School", "Road Trips", "Superpowers", "Robots", "Holidays"],
            };
      const curType = state.bankType || bankMeta.types[0];
      const samples = state.bankSamples || [];
      const samplesHtml = samples
        .map((it, idx) => {
          let inner = "";
          if (draft.template === "trivia") {
            inner = `
              <div style="font-weight:700; font-size:0.86rem;">${esc(it.text)}</div>
              <div style="display:grid; grid-template-columns:1fr 1fr; gap:4px; margin-top:4px;">
                ${(it.options || [])
                  .map((o, oi) => `<div style="font-size:0.75rem; padding:3px 7px; border-radius:7px; background:${Number(it.answerIndex) === oi ? "rgba(5,150,105,0.14)" : "var(--surface-inset, #f2f2ee)"}; border:1px solid ${Number(it.answerIndex) === oi ? "var(--success, #059669)" : "var(--border)"};">${"ABCD"[oi]}: ${esc(o)}</div>`)
                  .join("")}
              </div>
            `;
          } else if (draft.template === "bubble-pop") {
            inner = `<span class="meta-pill" style="font-weight:800;">🫧 ${esc(it)}</span>`;
          } else {
            inner = `<div style="font-weight:700; font-size:0.86rem;">${esc(it.text || it)}</div>`;
          }
          return `
            <div class="studio-item-row" style="gap:5px; padding:8px 10px;">
              <div class="studio-item-head">
                <span>Sample #${idx + 1}</span>
                <button type="button" class="btn btn-ghost btn-sm" style="min-height:24px; padding:1px 7px;" data-bank-remove="${idx}">×</button>
              </div>
              ${inner}
            </div>
          `;
        })
        .join("");

      return `
        <div class="proposal-card" style="padding:14px; gap:10px; border-color:var(--primary-border, #c7d2fe); background:var(--primary-soft, #eef2ff);">
          <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap;">
            <div>
              <div class="final-def-eyebrow" style="color:var(--primary, #4f46e5);">Next Step • Describe ${esc(bankMeta.noun)} Repository</div>
              <div style="font-size:0.82rem; color:var(--text-muted);">Describe exactly what ${esc(bankMeta.noun.toLowerCase())} belong in this game. Kid-safe (ages 6–12).</div>
            </div>
            <button type="button" id="btn-bank-skip" class="btn btn-ghost btn-sm" style="min-height:28px; padding:2px 10px;">Skip</button>
          </div>

          <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:flex-end;">
            <div style="flex:1; min-width:220px;">
              <label class="field-label" for="bank-theme-input">Repository Description</label>
              <input id="bank-theme-input" class="text-input" type="text" placeholder="e.g. Mix of easy dinosaur &amp; volcano facts for ages 6–9" value="${esc(state.bankTheme)}" />
            </div>
            <div style="width:120px;">
              <label class="field-label" for="bank-count-select">Size</label>
              <select id="bank-count-select" class="text-input">
                ${[10, 15, 20, 30, 50].map((c) => `<option value="${c}" ${Number(state.bankCount) === c ? "selected" : ""}>${c} items</option>`).join("")}
              </select>
            </div>
          </div>

          <div class="chip-row">
            ${bankMeta.themes.slice(0, 4).map((th) => `<button type="button" class="prompt-chip" data-bank-theme="${esc(th)}">+ ${esc(th)}</button>`).join("")}
          </div>

          <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
            <button type="button" id="btn-bank-generate" class="btn btn-ghost btn-sm" ${state.bankBusy ? "disabled" : ""}>
              ${state.bankBusy ? "Generating…" : samples.length ? "↻ New Samples" : "✨ Preview 5 Samples"}
            </button>
            <button type="button" id="btn-bank-save-plan" class="btn btn-gold btn-sm" ${state.bankBusy ? "disabled" : ""}>
              ✓ Save Plan for Build →
            </button>
          </div>

          ${state.bankSummary ? `<div style="font-size:0.8rem; color:var(--text-muted);">${esc(state.bankSummary)}</div>` : ""}
          ${
            samples.length
              ? `<div class="studio-item-list" style="max-height:240px;">${samplesHtml}</div>
                 <form id="bank-feedback-form" class="cs-composer">
                   <input id="bank-feedback-input" class="text-input" type="text" placeholder="Steer samples (e.g. 'easier', 'more ocean facts')…" value="${esc(state.bankFeedback)}" ${state.bankBusy ? "disabled" : ""} />
                   <button type="submit" class="btn btn-ghost btn-sm" ${state.bankBusy ? "disabled" : ""}>↻ Refine</button>
                 </form>`
              : ""
          }
        </div>
      `;
    };

    let tabBody = "";
    if (tab === "details") {
      const ed = ensureEditorDraft(game);
      const themes = Object.keys(state.themes || { midnight: {}, coral: {}, purple: {}, forest: {}, ocean: {} });
      tabBody = `
        <form id="studio-details-form" style="display:flex; flex-direction:column; gap:12px;">
          <div class="studio-form-grid">
            <div>
              <label class="field-label" for="ed-title">Title</label>
              <input id="ed-title" class="text-input" type="text" maxlength="40" value="${esc(ed.title || "")}" required />
            </div>
            <div style="max-width:100px;">
              <label class="field-label" for="ed-icon">Icon</label>
              <input id="ed-icon" class="text-input" type="text" maxlength="8" value="${esc(ed.icon || "🎮")}" />
            </div>
            <div>
              <label class="field-label" for="ed-theme">Theme</label>
              <select id="ed-theme" class="text-input">
                ${themes.map((t) => `<option value="${esc(t)}" ${ed.theme === t ? "selected" : ""}>${esc(state.themes?.[t]?.name || t)}</option>`).join("")}
              </select>
            </div>
          </div>

          <div>
            <label class="field-label" for="ed-tagline">Tagline</label>
            <input id="ed-tagline" class="text-input" type="text" maxlength="180" value="${esc(ed.tagline || "")}" />
          </div>

          <div class="studio-form-grid">
            <div>
              <label class="field-label" for="ed-target-score">Target Score</label>
              <input id="ed-target-score" class="text-input" type="number" min="3" max="100" value="${Number(ed.settings?.targetScore ?? 25)}" />
            </div>
            <div>
              <label class="field-label" for="ed-timer">Timer (s, 0 = off)</label>
              <input id="ed-timer" class="text-input" type="number" min="0" max="180" value="${Number(ed.settings?.timerSeconds ?? 30)}" />
            </div>
            ${
              ed.template === "trivia"
                ? `<div>
                     <label class="field-label" for="ed-points">Points / Right</label>
                     <input id="ed-points" class="text-input" type="number" min="1" max="20" value="${Number(ed.settings?.pointsCorrect ?? 2)}" />
                   </div>`
                : ""
            }
            <div>
              <label class="field-label" for="ed-min-players">Min Players</label>
              <input id="ed-min-players" class="text-input" type="number" min="1" max="30" value="${Number(ed.minPlayers ?? 2)}" />
            </div>
            <div>
              <label class="field-label" for="ed-max-players">Max Players</label>
              <input id="ed-max-players" class="text-input" type="number" min="1" max="30" value="${Number(ed.maxPlayers ?? 16)}" />
            </div>
            <div>
              <label class="field-label" for="ed-build-mode">Build Mode</label>
              <select id="ed-build-mode" class="text-input">
                <option value="template" ${(ed.buildMode || bpDesc.buildMode || "template") !== "custom-code" ? "selected" : ""}>Native Multiplayer</option>
                <option value="custom-code" ${(ed.buildMode || bpDesc.buildMode) === "custom-code" ? "selected" : ""}>Custom AI HTML5</option>
              </select>
            </div>
          </div>
          ${
            ed.template === "trivia"
              ? `<div style="display:flex; gap:14px; flex-wrap:wrap; align-items:center; padding:10px 12px; background:var(--surface-inset, #f2f2ee); border-radius:12px;">
                   <label class="checkbox-row"><input id="ed-team-mode" type="checkbox" ${ed.settings?.teamMode ? "checked" : ""} /><span>Teams</span></label>
                   <label style="display:inline-flex;align-items:center;gap:6px;font-size:0.84rem;font-weight:600;">
                     <span># Teams</span>
                     <select id="ed-team-count" class="text-input" style="width:auto;padding:3px 8px;font-size:0.82rem;">
                       ${[2, 3, 4].map((n) => `<option value="${n}" ${Number(ed.settings?.teamCount || 2) === n ? "selected" : ""}>${n}</option>`).join("")}
                     </select>
                   </label>
                   <label class="checkbox-row"><input id="ed-lightning-mode" type="checkbox" ${ed.settings?.lightningMode ? "checked" : ""} /><span>⚡ Lightning Round (rapid-fire)</span></label>
                   <label class="checkbox-row"><input id="ed-scribe-mode" type="checkbox" ${ed.settings?.scribeMode ? "checked" : ""} /><span>1 Scribe per Team</span></label>
                   <label class="checkbox-row"><input id="ed-alternating-turns" type="checkbox" ${ed.settings?.alternatingTurns ? "checked" : ""} /><span>Alternating Turns</span></label>
                   <label class="checkbox-row"><input id="ed-speed-bonus" type="checkbox" ${ed.settings?.speedBonus ? "checked" : ""} /><span>+1 Speed bonus</span></label>
                   <label class="checkbox-row"><input id="ed-streak-bonus" type="checkbox" ${ed.settings?.streakBonus ? "checked" : ""} /><span>+1 Streak bonus (3+)</span></label>
                   <label class="checkbox-row"><input id="ed-audio-mode" type="checkbox" ${ed.settings?.audioMode ? "checked" : ""} /><span>🎵 Song Clips (Host audio)</span></label>
                 </div>`
              : ""
          }

          <div style="border-top:1px solid var(--border); padding-top:12px; display:flex; flex-direction:column; gap:10px;">
            ${renderEditorContentForm(ed)}
          </div>

          <div style="display:flex; gap:10px; justify-content:flex-end; flex-wrap:wrap;">
            <button type="button" id="btn-reset-editor-form" class="btn btn-ghost btn-sm">Reset</button>
            <button type="submit" class="btn btn-gold" ${state.studioBusy ? "disabled" : ""}>${state.studioBusy ? "Saving…" : "Save Description"}</button>
          </div>
        </form>
      `;
    } else if (tab === "team") {
      const canDelete = state.user?.role === "admin" || (game.ownerEmail || "").toLowerCase() === (state.user?.email || "").toLowerCase();
      tabBody = `
        <div style="display:flex; flex-direction:column; gap:14px;">
          <div>
            <h3 style="margin:0 0 8px; font-size:0.95rem;">Collaborators</h3>
            <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:8px;">
              ${(game.editors || []).map((em) => `<span class="pill pill-round">${esc(em)}</span>`).join("")}
            </div>
            <form id="add-editor-form" class="cs-composer">
              <input id="coeditor-email-input" class="text-input" style="min-height:40px; font-size:0.9rem;" type="email" placeholder="friend@example.com" required />
              <button type="submit" class="btn btn-teal btn-sm">Add Editor</button>
            </form>
          </div>

          <div>
            <h3 style="margin:0 0 8px; font-size:0.95rem;">Recent History</h3>
            <div class="changelog-list">
              ${(game.changelog || [])
                .slice(0, 6)
                .map((c) => `<div>• <strong>v${c.version}</strong> — ${esc(c.note)}</div>`)
                .join("")}
            </div>
          </div>

          <div style="border-top:1px solid var(--border); padding-top:12px; display:flex; gap:8px; justify-content:space-between; flex-wrap:wrap; align-items:center;">
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
              ${game.historyCount > 0 ? `<button id="btn-rollback-game" class="btn btn-ghost btn-sm">↺ Rollback Previous</button>` : ""}
              ${canDelete && game.isBuiltin ? `<button type="button" id="btn-reset-builtin" class="btn btn-ghost btn-sm">↺ Reset to Built-in Template</button>` : ""}
              <button type="button" id="btn-toggle-publish" class="btn btn-ghost btn-sm">${game.published ? "Unpublish" : "Publish to Arcade"}</button>
            </div>
            ${canDelete ? `<button type="button" id="btn-delete-game" class="btn btn-coral btn-sm">Delete Game</button>` : ""}
          </div>
        </div>
      `;
    } else {
      const examples = (Array.isArray(savedDesc.editExamples) && savedDesc.editExamples.length
        ? savedDesc.editExamples
        : ["Add a fun streak bonus for back-to-back right answers", "Switch theme to coral and make rounds faster"]).slice(0, 3);
      const chatHtml = (state.editChat || [])
        .map((m) => `<div class="cs-msg ${m.role === "user" ? "user" : "assistant"}">${esc(m.text)}</div>`)
        .join("");

      const proposalBanner = hasProposal
        ? `<div class="proposal-card" style="padding:12px 14px;">
             <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
               <div style="font-size:0.86rem;">
                 <strong style="color:var(--gold);">New description ready on the left.</strong>
                 <span style="color:var(--text-muted);"> Keep chatting to refine, or confirm when it looks complete.</span>
               </div>
               <div style="display:flex; gap:8px; flex-wrap:wrap;">
                 <button type="button" id="btn-discard-proposal" class="btn btn-ghost btn-sm" ${state.studioBusy ? "disabled" : ""}>Discard</button>
                 <button type="button" id="btn-confirm-proposal" class="btn btn-gold btn-sm" ${state.studioBusy ? "disabled" : ""}>✓ Confirm Description</button>
               </div>
             </div>
             <div class="proposal-diff-list">
               ${state.editProposal.diff
                 .map(
                   (d) => `<div class="proposal-diff-row">
                     <span class="proposal-diff-field">${esc(d.field)}</span>
                     <div><span class="proposal-diff-old">${esc(d.before)}</span> → <span class="proposal-diff-new">${esc(d.after)}</span></div>
                   </div>`
                 )
                 .join("")}
             </div>
           </div>`
        : "";

      tabBody = `
        <div id="edit-chat-log" class="cs-chat-log">
          ${chatHtml}
          ${state.studioBusy ? `<div class="cs-msg assistant" style="opacity:0.7;">Updating proposed description…</div>` : ""}
        </div>

        ${proposalBanner}
        ${buildInlineRepoCard()}

        <div class="chip-row">
          ${examples.map((c) => `<button type="button" class="prompt-chip" data-quick-edit="${esc(c)}" ${state.studioBusy ? "disabled" : ""}>${esc(c)}</button>`).join("")}
        </div>

        <form id="studio-edit-form" class="cs-composer">
          <input
            id="edit-instruction-input"
            class="text-input"
            type="text"
            placeholder="Describe a change (you'll preview the full new description on the left)…"
            ${state.studioBusy ? "disabled" : ""}
            required
          />
          <button type="submit" class="btn btn-teal" ${state.studioBusy ? "disabled" : ""}>${state.studioBusy ? "…" : "Send"}</button>
        </form>
      `;
    }

    const showBuildingPanel = game.buildStatus === "building" || state.buildActive;
    const startedAtMs = game.buildStartedAt || state.buildStartedAt || Date.now();
    const buildPanel = showBuildingPanel
      ? (() => {
          const sec = Math.max(0, Math.floor((Date.now() - startedAtMs) / 1000));
          const st1 = sec >= 1 ? "done" : "active";
          const st2 = sec >= 1 ? "active" : "";
          const st3 = sec >= 22 ? "active" : "";
          return `
            <div class="cs-build-progress" role="status" aria-live="polite">
              <div class="cs-build-head">
                <div class="cs-build-title">
                  <span class="cs-spinner" aria-hidden="true"></span>
                  <span>Building "${esc(draft.title)}" into Staging…</span>
                </div>
                <span id="cs-build-elapsed" class="pill pill-round" style="font-variant-numeric:tabular-nums;">${sec}s elapsed</span>
              </div>
              <div class="cs-build-steps">
                <div class="cs-bstep ${st1}"><span>${st1 === "done" ? "✓" : "●"}</span><span>Reading finalized description</span></div>
                <div class="cs-bstep ${st2}"><span>${st2 === "active" ? "●" : "○"}</span><span>Coding Agent building game</span></div>
                <div class="cs-bstep ${st3}"><span>${st3 === "active" ? "●" : "○"}</span><span>Security &amp; Staging checks</span></div>
              </div>
              <div style="font-size:0.78rem; color:var(--text-muted);">You can leave this page and come back anytime — the build continues on the server and will show 🧪 Ready to Test when done.</div>
            </div>
          `;
        })()
      : "";

    const bannerText =
      game.buildStatus === "failed" && game.buildMessage
        ? game.buildMessage
        : changesRequested && inStaging
        ? `Editor feedback: ${game.reviewNote}`
        : state.studioSummary || (game.buildStatus === "ready" && inStaging ? game.buildMessage : "");
    const bannerIsError = game.buildStatus === "failed" || state.studioError;

    return `
      ${topBar}
      ${progressStrip}
      ${buildPanel}
      ${bannerText ? `<div class="cs-note-banner ${bannerIsError ? "error" : ""}">${esc(bannerText)}</div>` : ""}
      <div class="cs-split">
        ${blueprint}
        <section class="cs-workspace">
          ${tabs}
          ${tabBody}
        </section>
      </div>
    `;
  }

  function renderAdminInvites() {
    return `
      <div class="panel-card">
        <h2>✉ Invite Community Creators</h2>
        <p>Paste one or more email addresses (comma or newline separated) to generate single-use invite links so friends can sign in and add or create games.</p>
        <form id="batch-invite-form" style="display:flex; flex-direction:column; gap:10px;">
          <textarea id="batch-invite-emails" class="custom-prompts-area" placeholder="alice@example.com&#10;bob@example.com"></textarea>
          <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
            <label style="display:flex; align-items:center; gap:6px; font-size:0.86rem; color:var(--text-muted); font-weight:800;">
              Role:
              <select id="batch-invite-role" class="text-input" style="min-height:38px; padding:4px 10px; width:auto;">
                <option value="author" selected>Author (creates &amp; tests)</option>
                <option value="editor">Editor (reviews &amp; publishes)</option>
              </select>
            </label>
            <button type="submit" class="btn btn-gold btn-sm">Generate Invite Links</button>
          </div>
        </form>
      </div>

      <div class="panel-card">
        <h2 style="font-size:1.2rem;">Invites (${state.adminInvites.length})</h2>
        <div style="display:flex; flex-direction:column; gap:8px;">
          ${
            state.adminInvites.length === 0
              ? `<p>No invites yet — create one above!</p>`
              : state.adminInvites
                  .map((inv) => {
                    const link = `${state.serverInfo.baseUrl}/?invite=${inv.code}`;
                    const status = inv.revoked ? "Revoked" : inv.usedBy ? `Claimed by ${inv.usedBy}` : "Active";
                    return `
                      <div class="invite-row">
                        <div>
                          <strong>${esc(inv.email || "Any email")}</strong>
                          <span class="pill" style="margin-left:6px; background:var(--surface-inset); color:var(--ink); font-size:0.74rem;">${esc(inv.code)}</span>
                          <span style="color:var(--text-muted); margin-left:6px;">${esc(status)}</span>
                        </div>
                        <div style="display:flex; gap:6px;">
                          ${
                            !inv.revoked && !inv.usedBy
                              ? `<button class="btn btn-teal btn-sm" style="min-height:34px;" data-copy-invite="${esc(link)}">Copy Link</button>
                                 <button class="btn btn-coral btn-sm" style="min-height:34px;" data-revoke-invite="${esc(inv.code)}">Revoke</button>`
                              : ""
                          }
                        </div>
                      </div>
                    `;
                  })
                  .join("")
          }
        </div>
      </div>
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
        <div class="cue-card-eyebrow">Complete the phrase</div>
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
    }
    if (s.lightningMode) pills.push(`<span class="pill" style="background:#fef3c7;color:#92400e;border:1px solid #fcd34d;">⚡ Lightning Round (${s.timerSeconds || 30}s/team)</span>`);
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
    const target = room.settings.targetScore || 25;
    const topScore = room.players.length ? room.players[0].score : 0;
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
    const timerOptions = [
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
                     <div class="seg-group">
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
                     </div>
                     <div class="seg-group">
                       <span class="field-label">Round Timer</span>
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
          : `<form id="answer-form" class="answer-box"><input id="answer-input" class="dry-erase-input" type="text" maxlength="32" placeholder="Type one word..." value="${esc(state.draftAnswer)}" autocomplete="off" /><button type="submit" class="btn btn-teal btn-lg">Lock In Answer</button></form>`;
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
        ${
          showControls
            ? `<div class="host-controls">
                <button id="btn-skip-prompt" class="btn btn-ghost">↻ Skip Card</button>
                <button id="btn-reveal-now" class="btn btn-gold">${template === "prompt-vote" ? "Start Voting" : room.settings?.lightningMode ? "End Team Turn →" : "Reveal Answers Now"}</button>
              </div>`
            : ""
        }
      </section>
    `;
  }

  function renderVoting(room) {
    const me = getMe();
    const votedCount = room.players.filter((p) => p.voted).length;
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
        </div>
        <div class="vote-grid">
          ${(room.voteEntries || [])
            .map((e) => {
              const mine = e.isMine;
              return `
                <button class="vote-card ${me?.voted ? "" : ""}" data-vote-id="${esc(e.id)}" ${!me || mine ? "disabled" : ""}>
                  <div>"${esc(e.text)}"</div>
                  ${mine ? `<div style="font-size:0.78rem; color:var(--ink-soft); margin-top:6px;">(Your answer)</div>` : ""}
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

    return `
      <section class="stage-stack">
        <div class="reveal-banner">
          ${template === "trivia" ? renderFlagHtml(room.currentPrompt, true) : ""}
          ${template === "trivia" ? renderHostAudioCard(room, true) : ""}
          <div class="pill pill-code" style="margin-bottom:8px;">${esc(room.currentPrompt?.text || "")}</div>
          <h2>Time to Reveal!</h2>
          <p>${canEditGroups ? "Tap two cards to merge similar words, then award points." : "Let's see how everyone answered!"}</p>
        </div>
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
              return `
                <div class="group-card ${cls} ${canEditGroups ? "interactive" : ""} ${selected ? "selected" : ""}" style="animation-delay:${i * 70}ms" data-group-id="${esc(g.id)}">
                  <span class="group-points-badge">${badge}</span>
                  <div class="group-word">${esc(g.label)}</div>
                  <div class="group-players">
                    ${g.playerIds
                      .map((pid) => {
                        const p = playerMap[pid];
                        if (!p) return "";
                        return `<span class="mini-chip"><span class="mini-dot" style="background:${esc(p.color)}"></span><span>${esc(p.name)}</span>${room.teamScores ? renderTeamBadge(p.team) : ""}${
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

  function renderScored(room) {
    return `
      <section class="stage-stack">
        <div class="reveal-banner">
          <div class="pill pill-code" style="margin-bottom:8px;">Round ${room.round} Complete</div>
          <h2>Scoreboard</h2>
        </div>
        ${renderLeaderboard(room)}
        <div class="host-controls">
          ${room.isHost ? `<button id="btn-next-round" class="btn btn-gold btn-lg">Next Round →</button>` : `<span class="pill pill-round">Waiting for host...</span>`}
        </div>
      </section>
    `;
  }

  function renderFinished(room) {
    const names = room.winners.map((w) => w.name).join(" & ");
    return `
      <section class="stage-stack">
        <div class="victory-card">
          <div class="crown">👑</div>
          <h1 class="winner-title">${esc(names)} ${room.winners.length > 1 ? "Win!" : "Wins!"}</h1>
          <p style="color:var(--text-muted); margin:0;">Reached ${room.winners[0]?.score || room.settings.targetScore} points${
            room.template === "starshot" ? ` (${((room.winners[0]?.score || room.settings.targetScore) * 10).toLocaleString()} km altitude)` : ""
          } in ${room.round} rounds!</p>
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
    const canStart = room.players.length >= 2 || room.isPreview;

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
            </div>
            ${renderHostJoinCta(
              me,
              "Enter your name to play on this device and pick a team below. (Spymasters should use their own phone to keep the key private.)"
            )}
            <div class="cn-lobby-actions">
              ${
                room.isHost
                  ? `<button id="cn-shuffle-btn" class="btn btn-ghost btn-sm">🔀 Shuffle Teams</button>
                     <button id="cn-start-btn" class="btn btn-gold btn-lg" ${canStart ? "" : "disabled"}>
                       ${canStart ? "Start Game →" : "Need at least 2 players"}
                     </button>`
                  : `<div class="lobby-waiting-status">
                       <span class="join-link-live-dot" aria-hidden="true"></span>
                       <span>Pick your team &amp; role below — waiting for host to start…</span>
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
           <span>${cn.turnPhase === "clue" ? `Waiting for ${turnLabel}'s Spymaster clue…` : `${turnLabel}: Tap cards matching the clue!`}</span>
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
        return `
          <button
            type="button"
            class="cn-card ${stateCls} ${clickable ? "cn-clickable" : ""}"
            data-cn-idx="${card.index}"
            ${clickable ? "" : "disabled"}
            aria-label="${esc(card.word)}${revealed ? ` (${role})` : canSeeKey ? ` (${role})` : ""}"
          >
            ${revealed ? `<span class="cn-card-stamp">${role === "assassin" ? "☠" : "✓"}</span>` : ""}
            ${!revealed && canSeeKey && role === "assassin" ? `<span class="cn-card-badge">☠</span>` : ""}
            <span class="cn-word-en">${esc(card.word)}</span>
            ${card.telugu ? `<span class="cn-word-te">${esc(card.telugu)}</span>` : ""}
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
    if (room && room.phase === "lobby") {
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

    // Feature request modal trigger buttons (global handler lives in openFeatureModal / mountGlobalFeatureModal)
    document.getElementById("btn-open-feature-req")?.addEventListener("click", () => openFeatureModal());
    document.getElementById("btn-dash-feature-req")?.addEventListener("click", () => openFeatureModal());
    document.getElementById("btn-request-unsupported")?.addEventListener("click", () => {
      const activeGame = state.studioGames.find((g) => g.id === state.selectedStudioGameId);
      const unsupported = activeGame?.description?.unsupportedRules || [];
      openFeatureModal({
        category: "game-logic",
        gameId: activeGame?.id || "",
        gameTitle: activeGame?.title || "",
        title: unsupported.length ? `Support: ${unsupported[0]}` : "New game logic capability",
        details: unsupported.length
          ? `Needed for "${activeGame?.title || "game"}": ${unsupported.join(", ")}.`
          : "",
      });
    });
    document.querySelectorAll("[data-fr-status]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const id = sel.dataset.frStatus;
        const status = sel.value;
        const { ok, data } = await apiFetch("/api/studio/feature-request/status", {
          method: "POST",
          body: JSON.stringify({ id, status }),
        });
        if (!ok) return showToast(data.error || "Could not update status.", true);
        const item = (state.featureRequests || []).find((r) => r.id === id);
        if (item) item.status = data.request.status;
        render();
        showToast(`Marked as ${data.request.status}.`);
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
    document.getElementById("cn-start-btn")?.addEventListener("click", () => {
      sendAction({ type: "start_game" });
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
        const idx = parseInt(btn.dataset.cnIdx, 10);
        const res = await sendAction({ type: "cn_guess", index: idx });
        if (res?.type === "error") showToast(res.message, true);
      });
    });
    document.getElementById("cn-end-turn-btn")?.addEventListener("click", () => {
      sendAction({ type: "cn_end_turn" });
    });
    document.getElementById("cn-new-board")?.addEventListener("click", () => {
      sendAction({ type: "next_round" });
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
      if (state.customFrameGame.mode === "draft") {
        return `/studio/games/${encodeURIComponent(state.customFrameGame.id)}/test`;
      }
      return `/game/${encodeURIComponent(state.customFrameGame.id)}`;
    }
    if (state.view === "bubble") {
      return "/game/bubble-hop";
    }
    if (state.view === "studio" && state.user) {
      if (state.studioTab === "new") return "/studio/new";
      if (state.studioTab === "import") return "/studio/import";
      if (state.studioTab === "invites") return "/studio/invites";
      if (state.studioTab === "edit" && state.selectedStudioGameId) {
        const tabMap = { quick: "chat", details: "content", team: "settings" };
        const q = tabMap[state.editorTab] || "chat";
        return `/studio/games/${encodeURIComponent(state.selectedStudioGameId)}${q !== "chat" ? `?tab=${q}` : ""}`;
      }
      return "/studio";
    }
    if (state.view === "arcade" && state.pendingJoinCode) {
      return `/?room=${encodeURIComponent(state.pendingJoinCode)}`;
    }
    return "/";
  }

  function syncUrl(replace = false) {
    if (applyingPopState || !window.history?.pushState) return;
    const next = computeCurrentPath();
    const current = window.location.pathname + window.location.search;
    if (current === next) return;
    if (replace) window.history.replaceState(null, "", next);
    else window.history.pushState(null, "", next);
  }

  async function applyRouteFromUrl() {
    const pathname = window.location.pathname || "/";
    const params = new URLSearchParams(window.location.search);

    if (pathname === "/studio" || pathname.startsWith("/studio/")) {
      if (!state.user) {
        openAuthModal();
        return;
      }
      state.view = "studio";
      await loadStudioData();
      if (pathname === "/studio/new") {
        state.studioTab = "new";
      } else if (pathname === "/studio/import") {
        state.studioTab = "import";
      } else if (pathname === "/studio/invites") {
        state.studioTab = state.user.role === "admin" ? "invites" : "dashboard";
      } else if (pathname.startsWith("/studio/games/")) {
        const rest = pathname.slice("/studio/games/".length).split("/");
        const gid = decodeURIComponent(rest[0] || "");
        if (gid) state.selectedStudioGameId = gid;
        if (rest[1] === "test" && gid) {
          const g = state.studioGames.find((x) => x.id === gid);
          if (g && g.draft?.template === "custom-code" && g.draft?.content?.gameHtml) {
            state.customFrameGame = { id: g.id, title: g.draft.title, mode: "draft", previewToken: g.draftPreviewToken || "" };
            state.view = "custom";
            return;
          }
        }
        state.studioTab = "edit";
        const t = params.get("tab");
        if (t === "content") state.editorTab = "details";
        else if (t === "settings") state.editorTab = "team";
        else state.editorTab = "quick";
      } else {
        state.studioTab = "dashboard";
      }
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
      const isDraft = fg.mode === "draft" && state.user;
      if (isDraft && state.stagingErrorGameId !== fg.id) {
        state.stagingErrorGameId = fg.id;
        state.stagingErrors = [];
      }
      const errs = isDraft ? state.stagingErrors || [] : [];
      root.innerHTML = `
        <section class="bubble-stage" style="max-width:1100px;">
          <div class="bubble-hud" style="gap:8px;">
            <div style="font-size:1.05rem;">${esc(fg.title)} <span class="pill pill-round" style="margin-left:6px;">${isDraft ? "🧪 Staging Test" : "Live"}</span></div>
            <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
              ${isDraft ? `<button id="btn-custom-fix" class="btn btn-gold btn-sm">🔧 Fix Bug</button>` : ""}
              <button id="btn-custom-exit" class="btn btn-ghost btn-sm">← Back</button>
            </div>
          </div>
          ${
            isDraft
              ? `<div id="staging-error-bar" class="cs-note-banner error ${errs.length ? "" : "hidden"}" style="display:${errs.length ? "flex" : "none"}; justify-content:space-between; align-items:flex-start; gap:10px; flex-wrap:wrap;">
                   <div style="min-width:0; flex:1;">
                     <strong>⚠ Runtime error captured in Staging:</strong>
                     <div id="staging-error-list" style="margin-top:4px; font-family:ui-monospace,monospace; font-size:0.82rem;">
                       ${errs.map((x) => `<div>• ${esc(x)}</div>`).join("")}
                     </div>
                   </div>
                   <button id="btn-error-autofix" class="btn btn-gold btn-sm" style="flex-shrink:0;">🔧 Fix in Coding Agent</button>
                 </div>`
              : ""
          }
          <div class="bubble-canvas-wrap" style="height:min(76dvh,680px); background:#eef2ff;">
            <iframe
              src="/api/arcade/custom-html?id=${encodeURIComponent(fg.id)}&mode=${encodeURIComponent(fg.mode)}${isDraft && fg.previewToken ? `&preview=${encodeURIComponent(fg.previewToken)}` : ""}"
              sandbox="allow-scripts"
              title="${esc(fg.title)}"
              style="width:100%; height:100%; border:0; display:block;"
            ></iframe>
          </div>
        </section>
      `;
      document.getElementById("btn-custom-exit")?.addEventListener("click", () => {
        state.customFrameGame = null;
        state.view = isDraft ? "studio" : "arcade";
        render();
      });
      const openFixPrompt = async () => {
        const captured = (state.stagingErrors || []).join(" | ");
        const defaultNote = captured
          ? "Fix this runtime error so the game starts and plays cleanly."
          : "The game doesn't start when I click Play — fix the start button and any JS errors.";
        const note = window.prompt(
          captured
            ? `Captured error:\n${captured}\n\nOptional note for the Coding Agent:`
            : "Describe what went wrong in Staging so the Coding Agent can patch it:",
          defaultNote
        );
        if (note === null) return;
        await triggerFixStagingBuild(fg.id, captured, note.trim());
      };
      document.getElementById("btn-custom-fix")?.addEventListener("click", openFixPrompt);
      document.getElementById("btn-error-autofix")?.addEventListener("click", openFixPrompt);
      return;
    }

    if (state.view === "bubble") {
      stopStarshotLaunch();
      root.innerHTML = renderBubbleView();
      mountBubbleGame();
    } else if (state.view === "studio" && state.user) {
      stopBubbleGame();
      stopStarshotLaunch();
      root.innerHTML = renderStudio();
      bindStudioEvents();
    } else {
      stopBubbleGame();
      stopStarshotLaunch();
      root.innerHTML = renderArcadeHub();
      bindArcadeEvents();
    }
  }

  function bindArcadeEvents() {
    const openCreateFromFront = async () => {
      if (!state.user) {
        openAuthModal();
        return;
      }
      state.studioTab = "new";
      state.view = "studio";
      await loadStudioData();
      render();
    };
    document.getElementById("btn-hero-create")?.addEventListener("click", openCreateFromFront);
    document.getElementById("card-create-game")?.addEventListener("click", openCreateFromFront);
    document.getElementById("card-create-game")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        openCreateFromFront();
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
      const data = await sendAction({ type: "join_room", code, name });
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
        const data = await sendAction({ type: "create_room", gameId });
        if (data && data.code) {
          state.roomCode = data.code;
          state.role = "host";
          saveSession({ roomCode: data.code, role: "host", clientId: state.clientId });
          connectSSE();
        }
      });
    });

    document.querySelectorAll("[data-edit-game]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        state.selectedStudioGameId = btn.dataset.editGame;
        state.studioTab = "edit";
        state.view = "studio";
        await loadStudioData();
        render();
      });
    });
  }

  function bindStudioEvents() {
    document.getElementById("btn-sign-out")?.addEventListener("click", () => {
      state.authToken = null;
      state.user = null;
      saveSession({ authToken: "" });
      state.view = "arcade";
      render();
    });

    document.getElementById("btn-tab-dashboard")?.addEventListener("click", async () => {
      state.studioTab = "dashboard";
      state.editorDraft = null;
      state.studioSummary = "";
      await loadStudioData();
      render();
    });
    document.getElementById("btn-empty-new")?.addEventListener("click", () => {
      state.studioTab = "new";
      state.editorDraft = null;
      state.studioSummary = "";
      render();
    });
    document.getElementById("btn-empty-import")?.addEventListener("click", () => {
      state.studioTab = "import";
      state.editorDraft = null;
      state.studioSummary = "";
      render();
    });
    document.querySelectorAll("[data-studio-preview]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.studioPreview;
        const g = state.studioGames.find((x) => x.id === gid);
        if (g && g.draft?.template === "custom-code" && g.draft?.content?.gameHtml) {
          state.customFrameGame = { id: g.id, title: g.draft.title, mode: "draft", previewToken: g.draftPreviewToken || "" };
          state.view = "custom";
          render();
          return;
        }
        const data = await sendAction({
          type: "create_room",
          gameId: gid,
          previewDraft: true,
        });
        if (data && data.code) {
          state.roomCode = data.code;
          state.role = "host";
          connectSSE();
        }
      });
    });
    document.querySelectorAll("[data-studio-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.studioFilter = btn.dataset.studioFilter;
        render();
      });
    });
    document.querySelectorAll("[data-bp-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.bpView = btn.dataset.bpView;
        render();
      });
    });
    document.querySelectorAll("[data-pick-template]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.createTemplate = btn.dataset.pickTemplate;
        render();
      });
    });
    document.querySelectorAll("[data-editor-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.editorTab = btn.dataset.editorTab;
        if (state.editorTab === "details") {
          const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
          if (g) ensureEditorDraft(g);
        }
        render();
      });
    });

    const applyEditInstruction = async (instruction) => {
      const clean = String(instruction || "").trim();
      if (!clean || !state.selectedStudioGameId || state.studioBusy) return;
      state.editChat.push({ role: "user", text: clean });
      state.studioBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/propose-edit", {
        method: "POST",
        body: JSON.stringify({
          gameId: state.selectedStudioGameId,
          instruction: clean,
          proposedConfig: state.editProposal?.config || null,
        }),
      });
      state.studioBusy = false;
      if (!ok) {
        state.editChat.pop();
        render();
        const inp = document.getElementById("edit-instruction-input");
        if (inp) inp.value = clean;
        showToast(data.error || "Could not propose edit.", true);
        return;
      }
      state.editChat.push({ role: "assistant", text: data.reply || "Here is my proposed update — review below!" });
      state.editProposal = {
        config: data.proposedConfig,
        description: data.proposedDescription,
        diff: data.diff || [],
        hasChanges: Boolean(data.hasChanges),
      };
      render();
      const logEl = document.getElementById("edit-chat-log");
      if (logEl) logEl.scrollTop = logEl.scrollHeight;
    };

    document.getElementById("btn-confirm-proposal")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId || !state.editProposal?.config || state.studioBusy) return;
      state.studioBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/confirm-spec", {
        method: "POST",
        body: JSON.stringify({
          gameId: state.selectedStudioGameId,
          config: state.editProposal.config,
        }),
      });
      state.studioBusy = false;
      if (!ok) {
        render();
        showToast(data.error || "Could not confirm description update.", true);
        return;
      }
      state.editProposal = null;
      state.editorDraft = null;
      state.lastVerification = null;
      state.studioSummary = data.summary;
      state.editChat.push({
        role: "assistant",
        text: `Confirmed! Saved as Spec v${data.game.descVersion}. Press "Build Game" at the top to apply this update to Staging.`,
      });
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-discard-proposal")?.addEventListener("click", () => {
      state.editProposal = null;
      state.editChat.push({ role: "assistant", text: "Discarded that proposal. Your saved description is untouched!" });
      render();
      showToast("Proposal discarded — no changes saved.");
    });

    document.getElementById("btn-mark-tested")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/mark-tested", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not mark staging tested.", true);
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.querySelectorAll("[data-quick-edit]").forEach((btn) => {
      btn.addEventListener("click", () => applyEditInstruction(btn.dataset.quickEdit));
    });

    document.getElementById("btn-tab-new")?.addEventListener("click", () => {
      state.studioTab = "new";
      state.editorDraft = null;
      state.studioSummary = "";
      render();
    });
    document.getElementById("btn-tab-import")?.addEventListener("click", () => {
      state.studioTab = "import";
      state.editorDraft = null;
      state.studioSummary = "";
      render();
    });
    document.getElementById("btn-tab-invites")?.addEventListener("click", async () => {
      state.studioTab = "invites";
      await loadStudioData();
      render();
    });

    document.querySelectorAll("[data-select-game]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedStudioGameId = btn.dataset.selectGame;
        state.studioTab = "edit";
        state.editorTab = "quick";
        state.editorDraft = null;
        state.studioSummary = "";
        render();
      });
    });

    document.getElementById("btn-quick-start-template")?.addEventListener("click", async () => {
      if (!state.createTemplate || state.createTemplate === "auto" || state.studioBusy) return;
      state.studioBusy = true;
      render();
      const starterPrompt = `Create a new ${templateLabel(state.createTemplate)} game`;
      const { ok, data } = await apiFetch("/api/studio/create", {
        method: "POST",
        body: JSON.stringify({ instruction: starterPrompt, template: state.createTemplate }),
      });
      state.studioBusy = false;
      if (!ok) {
        render();
        showToast(data.error || "Could not create starter game.", true);
        return;
      }
      state.selectedStudioGameId = data.game.id;
      state.studioTab = "edit";
      state.editorTab = "details";
      state.editorDraft = null;
      state.studioSummary = data.summary || `Created "${data.game.title}". Edit details & content below!`;
      await loadStudioData();
      render();
      showToast(`Created "${data.game.title}" — customize it below!`);
    });

    document.getElementById("btn-chat-reset")?.addEventListener("click", () => {
      state.studioDraftConfig = null;
      state.studioDraftDesc = null;
      state.studioChat = [];
      state.studioChatSuggestions = [
        "90s movie trivia quiz",
        "Road trip prompt & vote",
        "Space bubble typing",
        "Taco Night word match",
      ];
      render();
    });

    const saveCurrentDraft = async (playtestAfter = false) => {
      if (!state.studioDraftConfig || state.studioBusy) return;
      state.studioBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/save-draft", {
        method: "POST",
        body: JSON.stringify({ config: state.studioDraftConfig, publishNow: false }),
      });
      state.studioBusy = false;
      if (!ok) {
        render();
        return showToast(data.error || "Could not save draft.", true);
      }
      state.selectedStudioGameId = data.game.id;
      state.studioDraftConfig = null;
      state.studioDraftDesc = null;
      state.editorDraft = null;
      state.studioSummary = data.summary;
      await loadStudioData();
      if (playtestAfter) {
        const roomRes = await sendAction({
          type: "create_room",
          gameId: data.game.id,
          previewDraft: true,
        });
        if (roomRes && roomRes.code) {
          state.roomCode = roomRes.code;
          state.role = "host";
          connectSSE();
          showToast("Playtest room ready with simulated bot players!");
          return;
        }
      }
      state.studioTab = "edit";
      state.editorTab = "quick";
      render();
      showToast(`Saved draft "${data.game.title}"!`);
    };

    document.getElementById("btn-save-draft-playtest")?.addEventListener("click", () => saveCurrentDraft(true));
    document.getElementById("btn-save-draft-only")?.addEventListener("click", () => saveCurrentDraft(false));

    const submitStudioChat = async (text) => {
      const clean = String(text || "").trim();
      if (!clean || state.studioBusy) return;
      state.studioChat.push({ role: "user", text: clean });
      state.studioChatSuggestions = [];
      state.studioBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/chat", {
        method: "POST",
        body: JSON.stringify({
          messages: state.studioChat,
          template: state.createTemplate === "auto" ? "" : state.createTemplate || "",
          currentDraft: state.studioDraftConfig || null,
        }),
      });
      state.studioBusy = false;
      if (!ok) {
        state.studioChat.pop();
        render();
        const inp = document.getElementById("create-instruction-input");
        if (inp) inp.value = clean;
        showToast(data.error || "Could not process your request.", true);
        return;
      }
      state.studioChat.push({ role: "assistant", text: data.reply || "Got it!" });
      if (data.status === "clarify") {
        state.studioChatSuggestions = data.suggestions || [];
      } else if ((data.status === "ready" || data.status === "draft_updated") && data.config) {
        state.studioDraftConfig = data.config;
        state.studioDraftDesc = data.description || null;
        state.studioSummary = data.summary || "";
      }
      render();
      const logEl = document.getElementById("studio-chat-log");
      if (logEl) logEl.scrollTop = logEl.scrollHeight;
    };

    document.querySelectorAll("[data-chat-suggest]").forEach((btn) => {
      btn.addEventListener("click", () => submitStudioChat(btn.dataset.chatSuggest));
    });

    document.getElementById("studio-create-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("create-instruction-input");
      const val = (input?.value || "").trim();
      if (!val) return;
      if (input) input.value = "";
      await submitStudioChat(val);
    });

    document.getElementById("studio-import-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const raw = document.getElementById("import-json-input")?.value || "";
      let parsed;
      try {
        parsed = JSON.parse(raw);
      } catch {
        return showToast("Invalid JSON — check commas and quotes.", true);
      }
      const publishNow = Boolean(document.getElementById("import-publish-now")?.checked);
      const { ok, data } = await apiFetch("/api/studio/create", {
        method: "POST",
        body: JSON.stringify({ importGame: parsed, publishNow }),
      });
      if (!ok) return showToast(data.error || "Import failed.", true);
      state.studioSummary = data.summary;
      state.selectedStudioGameId = data.game.id;
      state.studioTab = "edit";
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("studio-edit-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const instruction = (document.getElementById("edit-instruction-input")?.value || "").trim();
      await applyEditInstruction(instruction);
    });

    // --- Structured Details & Content Editor ---
    const syncEditorFormToState = () => {
      const ed = state.editorDraft;
      if (!ed) return;
      const titleEl = document.getElementById("ed-title");
      const iconEl = document.getElementById("ed-icon");
      const themeEl = document.getElementById("ed-theme");
      const taglineEl = document.getElementById("ed-tagline");
      const targetEl = document.getElementById("ed-target-score");
      const timerEl = document.getElementById("ed-timer");
      const ptsEl = document.getElementById("ed-points");
      const minEl = document.getElementById("ed-min-players");
      const maxEl = document.getElementById("ed-max-players");
      if (titleEl) ed.title = titleEl.value.trim();
      if (iconEl) ed.icon = iconEl.value.trim() || "🎮";
      if (themeEl) ed.theme = themeEl.value;
      if (taglineEl) ed.tagline = taglineEl.value.trim();
      ed.settings = ed.settings || {};
      if (targetEl) ed.settings.targetScore = Number(targetEl.value) || 25;
      if (timerEl) ed.settings.timerSeconds = Number(timerEl.value) || 0;
      if (ptsEl) ed.settings.pointsCorrect = Number(ptsEl.value) || 2;
      if (minEl) ed.minPlayers = Number(minEl.value) || 2;
      if (maxEl) ed.maxPlayers = Number(maxEl.value) || 16;
      const bmEl = document.getElementById("ed-build-mode");
      if (bmEl) ed.buildMode = bmEl.value === "custom-code" ? "custom-code" : "template";
      const tmEl = document.getElementById("ed-team-mode");
      if (tmEl) ed.settings.teamMode = Boolean(tmEl.checked);
      const tcEl = document.getElementById("ed-team-count");
      if (tcEl) ed.settings.teamCount = Math.max(2, Math.min(4, Number(tcEl.value) || 2));
      const lmEl = document.getElementById("ed-lightning-mode");
      if (lmEl) {
        ed.settings.lightningMode = Boolean(lmEl.checked);
        if (ed.settings.lightningMode) ed.settings.teamMode = true;
      }
      const scEl = document.getElementById("ed-scribe-mode");
      if (scEl) {
        ed.settings.scribeMode = Boolean(scEl.checked);
        if (ed.settings.scribeMode) ed.settings.teamMode = true;
      }
      const atEl = document.getElementById("ed-alternating-turns");
      if (atEl) {
        ed.settings.alternatingTurns = Boolean(atEl.checked);
        if (ed.settings.alternatingTurns) ed.settings.teamMode = true;
      }
      const sbEl = document.getElementById("ed-speed-bonus");
      if (sbEl) ed.settings.speedBonus = Boolean(sbEl.checked);
      const stEl = document.getElementById("ed-streak-bonus");
      if (stEl) ed.settings.streakBonus = Boolean(stEl.checked);
      const amEl = document.getElementById("ed-audio-mode");
      if (amEl) {
        ed.settings.audioMode = Boolean(amEl.checked);
        if (ed.settings.audioMode) ed.settings.audioHostOnly = true;
      }

      ed.content = ed.content || {};
      if (ed.template === "blank-slate") {
        ed.content.prompts = ed.content.prompts || [];
        document.querySelectorAll("[data-item-blank]").forEach((sel) => {
          const i = Number(sel.dataset.itemBlank);
          if (ed.content.prompts[i]) {
            ed.content.prompts[i].blank = sel.value === "before" ? "before" : "after";
          }
        });
        document.querySelectorAll("[data-item-word]").forEach((inp) => {
          const i = Number(inp.dataset.itemWord);
          if (ed.content.prompts[i]) {
            const w = inp.value.trim().toUpperCase();
            ed.content.prompts[i].word = w;
            ed.content.prompts[i].text = ed.content.prompts[i].blank === "before" ? `____ ${w}` : `${w} ____`;
          }
        });
      } else if (ed.template === "prompt-vote") {
        ed.content.prompts = ed.content.prompts || [];
        document.querySelectorAll("[data-item-text]").forEach((inp) => {
          const i = Number(inp.dataset.itemText);
          if (ed.content.prompts[i]) ed.content.prompts[i].text = inp.value;
        });
      } else if (ed.template === "trivia") {
        ed.content.questions = ed.content.questions || [];
        document.querySelectorAll("[data-item-text]").forEach((inp) => {
          const i = Number(inp.dataset.itemText);
          if (ed.content.questions[i]) ed.content.questions[i].text = inp.value;
        });
        document.querySelectorAll("[data-item-opt]").forEach((inp) => {
          const [iStr, oStr] = inp.dataset.itemOpt.split(":");
          const i = Number(iStr);
          const oi = Number(oStr);
          if (ed.content.questions[i]) {
            ed.content.questions[i].options = ed.content.questions[i].options || ["", "", "", ""];
            ed.content.questions[i].options[oi] = inp.value;
          }
        });
        document.querySelectorAll("[data-item-ans]").forEach((sel) => {
          const i = Number(sel.dataset.itemAns);
          if (ed.content.questions[i]) ed.content.questions[i].answerIndex = Number(sel.value) || 0;
        });
      } else if (ed.template === "bubble-pop") {
        const bw = document.getElementById("ed-bubble-words");
        if (bw) {
          ed.content.words = bw.value
            .split(/[\n,;]+/)
            .map((w) => w.trim().toUpperCase())
            .filter(Boolean);
        }
      }
    };

    document.getElementById("ed-audio-mode")?.addEventListener("change", () => {
      syncEditorFormToState();
      render();
    });
    document.querySelectorAll("[data-itunes-preview]").forEach((btn) => {
      btn.addEventListener("click", () => {
        playHostAudio(btn.dataset.itunesPreview, 15);
      });
    });
    document.querySelectorAll("[data-itunes-clear]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncEditorFormToState();
        const idx = Number(btn.dataset.itunesClear);
        const q = state.editorDraft?.content?.questions?.[idx];
        if (q) {
          delete q.audioUrl;
          delete q.songTitle;
          delete q.artistName;
          delete q.clipSeconds;
        }
        stopHostAudio();
        render();
      });
    });
    document.querySelectorAll("[data-itunes-search]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = Number(btn.dataset.itunesSearch);
        const inp = document.querySelector(`[data-itunes-input="${idx}"]`);
        const box = document.querySelector(`[data-itunes-results="${idx}"]`);
        const qText = (inp?.value || "").trim();
        if (!qText) return showToast("Type a song or movie name to search iTunes.", true);
        if (box) box.innerHTML = `<div style="font-size:0.78rem;color:var(--text-muted);">Searching iTunes previews…</div>`;
        const { ok, data } = await apiFetch(`/api/studio/itunes-search?q=${encodeURIComponent(qText)}`);
        if (!ok) {
          if (box) box.innerHTML = "";
          return showToast(data.error || "Song search failed.", true);
        }
        const results = data.results || [];
        if (!results.length) {
          if (box) box.innerHTML = `<div style="font-size:0.78rem;color:var(--text-muted);">No kid-safe song previews found. Try another movie or song title.</div>`;
          return;
        }
        if (box) {
          box.innerHTML = results
            .map(
              (r, ri) => `
              <div style="display:flex;align-items:center;gap:8px;justify-content:space-between;padding:5px 8px;background:#fff;border:1px solid var(--border);border-radius:8px;font-size:0.78rem;">
                <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><strong>${esc(r.trackName)}</strong> — ${esc(r.artistName)}</span>
                <button type="button" class="btn btn-ghost btn-sm" data-res-preview="${ri}" style="padding:2px 7px;font-size:0.72rem;">▶</button>
                <button type="button" class="btn btn-gold btn-sm" data-res-attach="${ri}" style="padding:2px 8px;font-size:0.72rem;">Attach</button>
              </div>`
            )
            .join("");
          box.querySelectorAll("[data-res-preview]").forEach((pBtn) => {
            pBtn.addEventListener("click", () => {
              const item = results[Number(pBtn.dataset.resPreview)];
              if (item?.previewUrl) playHostAudio(item.previewUrl, 15);
            });
          });
          box.querySelectorAll("[data-res-attach]").forEach((aBtn) => {
            aBtn.addEventListener("click", () => {
              syncEditorFormToState();
              const item = results[Number(aBtn.dataset.resAttach)];
              const q = state.editorDraft?.content?.questions?.[idx];
              if (q && item?.previewUrl) {
                q.audioUrl = item.previewUrl;
                q.songTitle = item.trackName;
                q.artistName = item.artistName;
                q.clipSeconds = 15;
                state.editorDraft.settings = state.editorDraft.settings || {};
                state.editorDraft.settings.audioMode = true;
                state.editorDraft.settings.audioHostOnly = true;
              }
              stopHostAudio();
              render();
              showToast(`Attached "${item?.trackName || "song"}" clip!`);
            });
          });
        }
      });
    });

    document.getElementById("btn-add-content-item")?.addEventListener("click", () => {
      syncEditorFormToState();
      const ed = state.editorDraft;
      if (!ed) return;
      ed.content = ed.content || {};
      if (ed.template === "blank-slate") {
        ed.content.prompts = ed.content.prompts || [];
        ed.content.prompts.push({ id: `c-${Date.now()}`, blank: "before", word: "PARTY", text: "____ PARTY" });
      } else if (ed.template === "prompt-vote") {
        ed.content.prompts = ed.content.prompts || [];
        ed.content.prompts.push({ id: `pv-${Date.now()}`, text: "New funny prompt..." });
      } else if (ed.template === "trivia") {
        ed.content.questions = ed.content.questions || [];
        ed.content.questions.push({
          id: `q-${Date.now()}`,
          text: "New trivia question?",
          options: ["Choice A", "Choice B", "Choice C", "Choice D"],
          answerIndex: 0,
        });
      }
      render();
    });

    document.querySelectorAll("[data-remove-item]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncEditorFormToState();
        const ed = state.editorDraft;
        const idx = Number(btn.dataset.removeItem);
        if (!ed || Number.isNaN(idx)) return;
        if (ed.template === "trivia" && Array.isArray(ed.content?.questions)) {
          ed.content.questions.splice(idx, 1);
        } else if (Array.isArray(ed.content?.prompts)) {
          ed.content.prompts.splice(idx, 1);
        }
        render();
      });
    });

    // --- Game-Type-Aware Question / Item Bank ---
    const runBankGenerate = async (feedbackOverride = null) => {
      if (!state.selectedStudioGameId || state.bankBusy) return;
      const themeEl = document.getElementById("bank-theme-input");
      const typeEl = document.getElementById("bank-type-select");
      const countEl = document.getElementById("bank-count-select");
      const fbEl = document.getElementById("bank-feedback-input");
      if (themeEl) state.bankTheme = themeEl.value.trim();
      if (typeEl) state.bankType = typeEl.value;
      if (countEl) state.bankCount = Number(countEl.value) || 5;
      if (feedbackOverride !== null) state.bankFeedback = feedbackOverride;
      else if (fbEl) state.bankFeedback = fbEl.value.trim();

      state.bankBusy = true;
      state.bankSummary = "";
      render();
      const { ok, data } = await apiFetch("/api/studio/generate-questions", {
        method: "POST",
        body: JSON.stringify({
          gameId: state.selectedStudioGameId,
          theme: (state.bankTheme || "General Kids Knowledge").split(",")[0].trim() || "General Kids Knowledge",
          questionType: state.bankType,
          count: 5,
          feedback: state.bankFeedback,
        }),
      });
      state.bankBusy = false;
      if (!ok) {
        render();
        showToast(data.error || "Could not generate samples.", true);
        return;
      }
      state.bankSamples = data.items || [];
      state.bankSummary = data.summary || "";
      render();
    };

    document.querySelectorAll("[data-bank-theme]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const th = btn.dataset.bankTheme;
        const parts = (state.bankTheme || "").split(",").map((x) => x.trim()).filter(Boolean);
        if (!parts.some((p) => p.toLowerCase() === th.toLowerCase())) {
          parts.push(th);
          state.bankTheme = parts.join(", ");
        }
        const inp = document.getElementById("bank-theme-input");
        if (inp) inp.value = state.bankTheme;
      });
    });
    document.getElementById("btn-bank-skip")?.addEventListener("click", () => {
      state.bankDismissedGameId = state.selectedStudioGameId;
      render();
    });
    document.getElementById("btn-bank-generate")?.addEventListener("click", () => runBankGenerate());
    document.getElementById("bank-feedback-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      runBankGenerate();
    });
    document.querySelectorAll("[data-bank-remove]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.bankRemove);
        if (!Number.isNaN(idx)) {
          state.bankSamples.splice(idx, 1);
          render();
        }
      });
    });
    document.getElementById("btn-bank-save-plan")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId || state.bankBusy) return;
      const themeEl = document.getElementById("bank-theme-input");
      const typeEl = document.getElementById("bank-type-select");
      const countEl = document.getElementById("bank-count-select");
      const fbEl = document.getElementById("bank-feedback-input");
      if (themeEl) state.bankTheme = themeEl.value.trim();
      if (typeEl) state.bankType = typeEl.value;
      if (countEl) state.bankCount = Number(countEl.value) || 15;
      if (fbEl) state.bankFeedback = fbEl.value.trim();

      state.bankBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/save-repository-plan", {
        method: "POST",
        body: JSON.stringify({
          gameId: state.selectedStudioGameId,
          description: state.bankTheme || "",
          themes: state.bankTheme || "General Kids Knowledge",
          questionType: state.bankType || "Custom",
          targetCount: state.bankCount,
          feedback: state.bankFeedback,
          approvedSamples: state.bankSamples || [],
        }),
      });
      state.bankBusy = false;
      if (!ok) {
        render();
        showToast(data.error || "Could not save repository plan.", true);
        return;
      }
      state.bankSamples = [];
      state.bankSummary = "";
      state.editorDraft = null;
      state.studioError = false;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-reset-editor-form")?.addEventListener("click", () => {
      state.editorDraft = null;
      render();
      showToast("Form reset to saved draft.");
    });

    document.getElementById("studio-details-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedStudioGameId || state.studioBusy) return;
      syncEditorFormToState();
      state.studioBusy = true;
      render();
      const { ok, data } = await apiFetch("/api/studio/update-draft", {
        method: "POST",
        body: JSON.stringify({
          gameId: state.selectedStudioGameId,
          config: state.editorDraft,
          note: `Updated "${state.editorDraft?.title || "game"}" details & content`,
        }),
      });
      state.studioBusy = false;
      if (!ok) {
        render();
        return showToast(data.error || "Could not save draft updates.", true);
      }
      state.editorDraft = null;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-discard-draft")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
      const label = g?.stage === "in_staging" ? "this Staging version" : "your unpublished draft changes";
      if (!window.confirm(`Discard ${label} and revert to Live v${g?.version || 1}?`)) return;
      const { ok, data } = await apiFetch("/api/studio/discard-draft", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not discard draft changes.", true);
      state.editorDraft = null;
      state.editProposal = null;
      state.lastVerification = null;
      state.studioError = false;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-toggle-publish")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
      if (!g) return;
      const { ok, data } = await apiFetch("/api/studio/set-published", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId, published: !g.published }),
      });
      if (!ok) return showToast(data.error || "Could not update publish status.", true);
      state.studioSummary = data.summary;
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-reset-builtin")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
      const targetTmpl = g?.builtinTemplate || "built-in";
      if (!window.confirm(`Reset "${g?.title || "this game"}" back to its built-in "${targetTmpl}" multiplayer template? Your current version will be saved in rollback history.`)) return;
      const { ok, data } = await apiFetch("/api/studio/reset-builtin", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not reset game to built-in template.", true);
      state.editorDraft = null;
      state.editProposal = null;
      state.lastVerification = null;
      state.studioError = false;
      state.studioSummary = data.summary;
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-delete-game")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
      if (!window.confirm(`Delete "${g?.title || "this game"}"? This cannot be undone.`)) return;
      const { ok, data } = await apiFetch("/api/studio/delete", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not delete game.", true);
      state.selectedStudioGameId = null;
      state.editorDraft = null;
      state.studioTab = "dashboard";
      state.studioSummary = "";
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-submit-review")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/submit-review", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not submit for review.", true);
      state.studioError = false;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-request-changes")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const note = window.prompt("Feedback for the Author (what should be changed before publishing)?", "Please polish the starting flow and retest in Staging.");
      if (note === null) return;
      const { ok, data } = await apiFetch("/api/studio/request-changes", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId, note: note.trim() }),
      });
      if (!ok) return showToast(data.error || "Could not send feedback.", true);
      state.studioError = false;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-publish-game")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/publish", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Publish failed.", true);
      state.studioSummary = data.summary;
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-rollback-game")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/rollback", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Rollback failed.", true);
      state.studioSummary = data.summary;
      await Promise.all([loadStudioData(), loadArcadeGames()]);
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-cancel-build")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/cancel-build", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId }),
      });
      if (!ok) return showToast(data.error || "Could not cancel build.", true);
      state.buildActive = false;
      state.studioBusy = false;
      state.studioError = false;
      state.studioSummary = data.summary;
      await loadStudioData();
      render();
      showToast(data.summary);
    });

    document.getElementById("btn-build-with-agent")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      state.studioError = false;
      state.studioSummary = "";
      state.buildStartedAt = Date.now();
      const { ok, data } = await apiFetch("/api/studio/build", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId, mode: "auto", async: true }),
      });
      if (!ok) {
        state.studioError = true;
        state.studioSummary = data.error || "Could not start build.";
        render();
        showToast(state.studioSummary, true);
        return;
      }
      if (Array.isArray(state.editChat)) {
        state.editChat.push({
          role: "assistant",
          text: "Build started in the background! You can leave this page and come back anytime — I'll show 🧪 Ready to Test once it's deployed to Staging.",
        });
      }
      state.studioSummary = data.summary || "Build started in background…";
      await loadStudioData();
      render();
      showToast("Build started — runs in background!");
    });

    document.getElementById("btn-preview-draft")?.addEventListener("click", async () => {
      if (!state.selectedStudioGameId) return;
      const g = state.studioGames.find((x) => x.id === state.selectedStudioGameId);
      if (g && g.stage === "in_staging") {
        await apiFetch("/api/studio/mark-tested", {
          method: "POST",
          body: JSON.stringify({ gameId: state.selectedStudioGameId }),
        });
      }
      if (g && g.draft?.template === "custom-code" && g.draft?.content?.gameHtml) {
        state.customFrameGame = { id: g.id, title: g.draft.title, mode: "draft", previewToken: g.draftPreviewToken || "" };
        state.view = "custom";
        render();
        return;
      }
      const data = await sendAction({
        type: "create_room",
        gameId: state.selectedStudioGameId,
        previewDraft: true,
      });
      if (data && data.code) {
        state.roomCode = data.code;
        state.role = "host";
        connectSSE();
      }
    });

    document.getElementById("add-editor-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = (document.getElementById("coeditor-email-input")?.value || "").trim();
      if (!email || !state.selectedStudioGameId) return;
      const { ok, data } = await apiFetch("/api/studio/add-editor", {
        method: "POST",
        body: JSON.stringify({ gameId: state.selectedStudioGameId, email }),
      });
      if (!ok) return showToast(data.error || "Could not add editor.", true);
      await loadStudioData();
      render();
      showToast(data.invite ? `Added ${email} + generated invite code ${data.invite.code}!` : `Added ${email} as co-editor!`);
    });

    document.getElementById("batch-invite-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const raw = document.getElementById("batch-invite-emails")?.value || "";
      const role = document.getElementById("batch-invite-role")?.value || "author";
      const { ok, data } = await apiFetch("/api/admin/invites", {
        method: "POST",
        body: JSON.stringify({ emails: raw, role }),
      });
      if (!ok) return showToast(data.error || "Failed to create invites.", true);
      state.adminInvites = data.invites || [];
      render();
      showToast(`Created ${data.created.length} invite link(s)!`);
    });

    document.querySelectorAll("[data-copy-invite]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(btn.dataset.copyInvite);
          showToast("Invite link copied!");
        } catch {
          showToast(btn.dataset.copyInvite);
        }
      });
    });

    document.querySelectorAll("[data-revoke-invite]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const { ok, data } = await apiFetch("/api/admin/invites/revoke", {
          method: "POST",
          body: JSON.stringify({ code: btn.dataset.revokeInvite }),
        });
        if (ok) {
          state.adminInvites = data.invites || [];
          render();
          showToast("Invite revoked.");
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
      document.getElementById("btn-replay-confetti")?.addEventListener("click", () => {
        launchConfetti(140);
        window.soundFX.win();
      });
      document.getElementById("btn-play-again")?.addEventListener("click", () => sendAction({ type: "reset_game" }));
    }
  }

  function renderGoogleSignInButton() {
    if (!state.authConfig.googleEnabled) return;
    const slot = document.getElementById("google-signin-slot");
    if (!slot) return;
    if (!window.google?.accounts?.id) {
      slot.innerHTML = `<span style="font-size:0.85rem; color:var(--text-muted);">Loading Google Sign-In...</span>`;
      setTimeout(renderGoogleSignInButton, 250);
      return;
    }
    slot.innerHTML = "";
    window.google.accounts.id.initialize({
      client_id: state.authConfig.googleClientId,
      callback: async (resp) => {
        const inviteCode = (document.getElementById("invite-code-input")?.value || "").trim();
        const { ok, data } = await apiFetch("/api/auth/google", {
          method: "POST",
          body: JSON.stringify({ idToken: resp.credential, inviteCode }),
        });
        if (!ok) return showToast(data.error || "Sign-in denied.", true);
        state.authToken = data.token;
        state.user = data.user;
        saveSession({ authToken: data.token });
        document.getElementById("auth-modal")?.classList.add("hidden");
        state.view = "studio";
        await loadStudioData();
        render();
        showToast(`Welcome, ${data.user.name}!`);
      },
    });
    window.google.accounts.id.renderButton(slot, {
      theme: "filled_blue",
      size: "large",
      text: "continue_with",
      width: 280,
    });
  }

  function openAuthModal(prefillCode = "") {
    const modal = document.getElementById("auth-modal");
    const codeInput = document.getElementById("invite-code-input");
    if (prefillCode && codeInput) codeInput.value = prefillCode;
    modal?.classList.remove("hidden");
    renderGoogleSignInButton();
  }

  function bindGlobalEvents() {
    const rulesModal = document.getElementById("rules-modal");
    const renameModal = document.getElementById("rename-modal");
    const authModal = document.getElementById("auth-modal");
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
    document.getElementById("btn-global-feature-req")?.addEventListener("click", () => {
      openFeatureModal();
    });
    document.getElementById("btn-nav-studio")?.addEventListener("click", async () => {
      if (!state.user) return openAuthModal();
      clearPendingJoin();
      state.view = "studio";
      state.studioTab = "dashboard";
      state.studioSummary = "";
      await loadStudioData();
      render();
    });

    document.getElementById("btn-rules")?.addEventListener("click", () => rulesModal?.classList.remove("hidden"));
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

    authModal?.querySelectorAll("[data-close-auth]").forEach((el) => el.addEventListener("click", () => authModal.classList.add("hidden")));
    document.getElementById("claim-invite-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const code = (document.getElementById("invite-code-input")?.value || "").trim();
      const email = (document.getElementById("invite-email-input")?.value || "").trim();
      const name = (document.getElementById("invite-name-input")?.value || "").trim();
      const { ok, data } = await apiFetch("/api/auth/claim-invite", {
        method: "POST",
        body: JSON.stringify({ code, email, name }),
      });
      if (!ok) return showToast(data.error || "Could not claim invite.", true);
      state.authToken = data.token;
      state.user = data.user;
      saveSession({ authToken: data.token });
      authModal?.classList.add("hidden");
      state.view = "studio";
      await loadStudioData();
      render();
      showToast(`Welcome to Creator Studio, ${data.user.name}!`);
    });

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
        authModal?.classList.add("hidden");
      }
    });
  }

  async function init() {
    const saved = loadSession();
    state.clientId = saved.clientId || genId();
    state.authToken = saved.authToken || null;
    state.muted = Boolean(saved.muted);
    window.soundFX.setMuted(state.muted);
    saveSession({ clientId: state.clientId });

    bindGlobalEvents();
    startTimerLoop();

    const [infoRes, authCfgRes] = await Promise.all([
      apiFetch("/api/server-info"),
      apiFetch("/api/auth/config"),
    ]);
    if (infoRes.ok) state.serverInfo = infoRes.data;
    if (authCfgRes.ok) {
      state.authConfig = authCfgRes.data;
      if (state.authConfig.googleEnabled) {
        const script = document.createElement("script");
        script.src = "https://accounts.google.com/gsi/client";
        script.async = true;
        document.head.appendChild(script);
      }
    }

    if (state.authToken) {
      const meRes = await apiFetch("/api/auth/me");
      if (meRes.ok && meRes.data.user) state.user = meRes.data.user;
      else {
        state.authToken = null;
        saveSession({ authToken: "" });
      }
    }

    await loadArcadeGames();

    const params = new URLSearchParams(window.location.search);
    const urlInvite = (params.get("invite") || "").trim().toUpperCase();
    const urlRoom = extractRoomCodeFromLocation();

    window.addEventListener("popstate", async () => {
      applyingPopState = true;
      await applyRouteFromUrl();
      render();
      applyingPopState = false;
    });

    if (urlInvite && !state.user) {
      render();
      openAuthModal(urlInvite);
      return;
    }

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
