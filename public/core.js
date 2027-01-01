// Shared state, session, theme, API calls, topbar, timer and toasts.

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
  const file = String(e.filename || "").split("/").pop().split("?")[0];
  const loc = e.lineno ? ` (${file} line ${e.lineno})` : "";
  recordClientError(`${e.message || "Script error"}${loc}`);
});

window.addEventListener("unhandledrejection", (e) => {
  const r = e?.reason;
  recordClientError(`Unhandled promise: ${(r && r.message) || r || "unknown"}`);
});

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
  themeBtn.querySelector(".topbar-action-icon").textContent = isDark ? "☀️" : "🌙";
  const label = isDark ? "Switch to light mode" : "Switch to dark mode";
  themeBtn.querySelector(".topbar-action-label").textContent = label;
  themeBtn.title = label;
  themeBtn.setAttribute("aria-label", label);
  if (state.room) themeBtn.removeAttribute("aria-pressed");
  else themeBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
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

function getMe() {
  if (!state.room) return null;
  return state.room.players.find((p) => p.id === state.clientId) || null;
}

function showToast(msg, isError = false, ms = 3400) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
}

// --- API Helpers ---
async function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (url === "/api/action" || url === "/api/arcade/track-play") {
    Object.assign(headers, analyticsRequestHeaders());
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
function getTimerTotalSec(room) {
  if (!room) return 45;
  const s = room.settings || {};
  if (room.template === "imposter" && room.phase === "voting") {
    return Math.max(30, Number(s.votingTimerSeconds) || 45);
  }
  if (room.template === "prompt-vote" && room.phase === "voting") {
    return Math.min(30, Number(s.timerSeconds) || 30);
  }
  return Number(s.timerSeconds) || 45;
}

function getTimerState(room, nowMs = Date.now()) {
  if (!room || !["writing", "voting"].includes(room.phase) || !room.roundEndsAt) return null;
  const nowServer = nowMs + (state.clockOffsetMs || 0);
  const remainMs = Math.max(0, room.roundEndsAt - nowServer);
  const remainSec = Math.ceil(remainMs / 1000);
  const totalSec = getTimerTotalSec(room);
  const totalMs = totalSec * 1000;
  const pct = totalMs > 0 ? Math.max(0, Math.min(100, (remainMs / totalMs) * 100)) : 0;
  return {
    remainMs,
    remainSec,
    totalSec,
    pct: Number(pct.toFixed(2)),
    urgent: remainSec <= 10,
  };
}

function renderTimerMarkup(room, wrapClass = "timer-wrap") {
  const t = getTimerState(room);
  if (!t) return "";
  const urg = t.urgent ? " urgent" : "";
  return `<div class="${wrapClass}"><div class="timer-bar"><div id="timer-fill" class="timer-fill${urg}" style="width:${t.pct}%"></div></div><div id="timer-num" class="timer-num${urg}">${t.remainSec}s</div></div>`;
}

function syncTimerDisplay() {
  const t = getTimerState(state.room);
  if (!t) return;
  const fill = document.getElementById("timer-fill");
  const num = document.getElementById("timer-num");
  if (fill) {
    fill.style.width = `${t.pct}%`;
    fill.classList.toggle("urgent", t.urgent);
  }
  if (num) {
    num.textContent = `${t.remainSec}s`;
    num.classList.toggle("urgent", t.urgent);
  }
  if (t.remainSec <= 5 && t.remainSec > 0 && state.lastTickSec !== t.remainSec) {
    state.lastTickSec = t.remainSec;
    if (state.room.isHost || state.role === "display") window.soundFX.tick();
  }
}

function startTimerLoop() {
  if (state.timerInterval) clearInterval(state.timerInterval);
  state.timerInterval = setInterval(syncTimerDisplay, 200);
}

// --- Topbar ---
function updateTopbar() {
  const topbar = document.getElementById("topbar");
  const menuBtn = document.getElementById("btn-room-menu");
  const roomPill = document.getElementById("room-pill");
  const roundPill = document.getElementById("round-pill");
  const muteBtn = document.getElementById("btn-mute");
  const leaveBtn = document.getElementById("btn-leave");
  const editNameBtn = document.getElementById("btn-edit-name");
  const nameLabel = document.getElementById("my-name-label");
  const hostLine = document.getElementById("room-menu-host");
  const endBtn = document.getElementById("btn-end-game");
  const navArcade = document.getElementById("btn-nav-arcade");
  const navAdmin = document.getElementById("btn-nav-admin");
  const navReleases = document.getElementById("btn-nav-releases");
  const navFeedback = document.getElementById("btn-nav-feedback");
  const ingameFeedback = document.getElementById("btn-ingame-feedback");

  const inRoom = Boolean(state.room);
  const inActiveGame = inRoom || state.view === "bubble" || state.view === "custom";

  if (topbar.classList.contains("topbar--room") !== inRoom) {
    // Set the tab order to match each layout, without moving focused controls on room updates.
    const actions = document.getElementById("room-menu-actions");
    const rulesBtn = document.getElementById("btn-rules");
    const themeBtn = document.getElementById("btn-theme");
    if (inRoom) {
      // How to play stays in the bar, so it is one tap away during a game.
      menuBtn.before(rulesBtn);
      actions.insertBefore(muteBtn, themeBtn);
      actions.append(ingameFeedback);
    } else {
      actions.insertBefore(rulesBtn, themeBtn);
      actions.insertBefore(ingameFeedback, rulesBtn);
      actions.insertBefore(themeBtn, muteBtn);
      menuBtn.setAttribute("aria-expanded", "false");
    }
    topbar.classList.toggle("topbar--room", inRoom);
    menuBtn.classList.toggle("hidden", !inRoom);
  }

  updateLeaveModal();
  if (inRoom) {
    roomPill.classList.remove("hidden");
    roomPill.textContent = state.room.code;
    roomPill.title = `Room code ${state.room.code}`;
    leaveBtn.classList.remove("hidden");
    navArcade.classList.add("hidden");
    navAdmin?.classList.add("hidden");
    navReleases?.classList.add("hidden");
    navFeedback?.classList.add("hidden");
    ingameFeedback?.classList.remove("hidden");
    const { round, template, settings } = state.room;
    const hasRound = round > 0;
    roundPill.classList.toggle("hidden", !hasRound);
    if (hasRound) {
      let label = `Round ${round}`;
      let compact = label;
      if (template === "trivia" && settings?.lightningMode) {
        const activeTeams =
          state.room.lightningActiveTeams && state.room.lightningActiveTeams.length
            ? state.room.lightningActiveTeams
            : getTriviaTeamIds(state.room);
        const rpt = Math.max(1, Math.min(5, Number(settings.roundsPerTeam || 2)));
        const totalTurns = Math.max(1, activeTeams.length * rpt);
        const cycleRound = Math.min(rpt, Math.ceil(round / Math.max(1, activeTeams.length)));
        const cycle = `${cycleRound}/${rpt}`;
        const turn = `Turn ${round}/${totalTurns}`;
        label = `Round ${cycle} · ${turn}`;
        compact = `R${cycle} ${turn}`;
      } else if (template === "most-likely" || template === "keep-one" || template === "mind-dial" || template === "hidden-artist") {
        const defaultCount =
          template === "hidden-artist"
            ? state.room.hiddenArtist?.totalRounds || Math.max(1, state.room.players.length)
            : template === "most-likely"
            ? 10
            : template === "keep-one"
            ? 7
            : 8;
        const count = Math.max(round, settings.roundCount || defaultCount);
        label += ` of ${count}`;
        compact += `/${count}`;
      } else if (template !== "codenames" && settings?.targetScore) {
        label += ` · Goal ${settings.targetScore}`;
        compact = `R${round} · Goal ${settings.targetScore}`;
      }
      roundPill.querySelector(".round-label-full").textContent = label;
      roundPill.querySelector(".round-label-compact").textContent = compact;
      roundPill.title = label;
    }
    const me = getMe();
    const hostName = state.room.players.find((p) => p.id === state.room.hostRef)?.name;
    hostLine.textContent = `Host: ${state.room.isHost ? "You" : hostName || "the shared screen"}`;
    hostLine.classList.remove("hidden");
    endBtn.classList.toggle("hidden", !state.room.isHost || state.room.phase === "lobby");
    if (me) {
      editNameBtn.classList.remove("hidden");
      nameLabel.textContent = me.name;
    } else {
      editNameBtn.classList.add("hidden");
    }
  } else {
    roomPill.classList.add("hidden");
    roundPill.classList.add("hidden");
    leaveBtn.classList.add("hidden");
    editNameBtn.classList.add("hidden");
    hostLine.classList.add("hidden");
    endBtn.classList.add("hidden");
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
  const soundLabel = state.muted ? "Unmute sound" : "Mute sound";
  muteBtn.querySelector(".topbar-action-icon").textContent = state.muted ? "🔇" : "🔊";
  muteBtn.querySelector(".topbar-action-label").textContent = soundLabel;
  muteBtn.setAttribute("aria-label", inRoom ? soundLabel : "Toggle sound");
  updateThemeButton();
}
