// Live room updates: the event stream, reconnecting and leaving.

// --- SSE ---
function connectSSE(opts = {}) {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  if (!state.roomCode || !state.clientId) return;

  const extra = opts.handoff ? "&handoff=1" : opts.reconnect ? "&reconnect=1" : "";
  const url = `/api/events?room=${encodeURIComponent(state.roomCode)}&clientId=${encodeURIComponent(
    state.clientId
  )}${extra}`;
  const es = new EventSource(url);
  state.eventSource = es;
  streamHeardAt = Date.now();
  let handoffConnected = false;

  es.onopen = () => {
    if (state.eventSource === es) {
      if (opts.handoff) handoffConnected = true;
      connectionBack();
    }
  };
  es.onerror = () => {
    if (state.eventSource !== es) return;
    connectionLost();
    // After a deploy handoff succeeds, never let EventSource auto-retry with handoff=1,
    // or later real reconnects would be misclassified as handoffs.
    if (opts.handoff && handoffConnected) {
      es.close();
      state.eventSource = null;
      retryResyncLater();
      return;
    }
    // The browser retries a dropped stream by itself, but not one the server refused.
    if (es.readyState === EventSource.CLOSED) retryResyncLater();
  };
  es.onmessage = (evt) => {
    if (state.eventSource === es) {
      if (opts.handoff) handoffConnected = true;
      streamHeardAt = Date.now();
      if (connectionLostAt) connectionBack();
    }
    try {
      const msg = JSON.parse(evt.data);
      if (msg.type === "reconnect") {
        // Graceful Blue/Green handoff: silently reconnect SSE with tiny jitter
        if (state.eventSource === es) {
          es.close();
          state.eventSource = null;
          setTimeout(() => {
            if (state.roomCode && state.clientId && !state.eventSource) {
              connectSSE({ handoff: true });
            }
          }, 250 + Math.floor(Math.random() * 500));
        }
        return;
      }
      if (msg.type === "session_expired") {
        disconnectRoom();
        showToast(sessionExpiredMessage(msg));
        return;
      }
      if (msg.type === "ha_draw") {
        if (typeof handleHiddenArtistDrawEvent === "function") handleHiddenArtistDrawEvent(msg);
        return;
      }
      if (msg.type === "state" && msg.room) {
        applyRoomState(msg.room, msg.event);
      }
    } catch (err) {
      // Goes into the player's bug report. Without it, a screen that failed to draw just looks stuck.
      recordClientError(`Room update failed: ${err?.message || err}`);
    }
  };
}

// --- Connection status ---
const SHOW_LOST_AFTER_MS = 700;
const SHOW_RECONNECT_AFTER_MS = 4000;

// A stream can look open after the phone slept, so replace it after this long in the background.
const STALE_AFTER_HIDDEN_MS = 5000;

// The first request can go out on a dead connection too, so give up on it sooner than on later ones.
const FIRST_RESYNC_TIMEOUT_MS = 4000;
const RESYNC_TIMEOUT_MS = 8000;

// The server sends something at least every 5 seconds (SSE_PING_SECONDS). When a phone changes network,
// its stream can go silent without an error, so replace a stream that was silent for this long.
const STREAM_SILENT_MS = 15000;
let streamHeardAt = 0;
let connectionLostAt = 0;
let resyncAttempt = 0;
let resyncFailures = 0;
let resyncTimer = null;
let hiddenAt = 0;

function connectionLost() {
  if (connectionLostAt || !state.roomCode) return;
  connectionLostAt = Date.now();
  setTimeout(updateConnectionStatus, SHOW_LOST_AFTER_MS + 20);
  setTimeout(updateConnectionStatus, SHOW_RECONNECT_AFTER_MS + 20);
}

function connectionBack() {
  connectionLostAt = 0;
  resyncFailures = 0;
  resyncAttempt += 1;
  clearTimeout(resyncTimer);
  updateConnectionStatus();
}

function updateConnectionStatus() {
  const lostFor = connectionLostAt ? Date.now() - connectionLostAt : 0;
  document.getElementById("connection-status")?.classList.toggle("hidden", lostFor < SHOW_LOST_AFTER_MS);
  document.getElementById("btn-reconnect")?.classList.toggle("hidden", lostFor < SHOW_RECONNECT_AFTER_MS);
}

function retryResyncLater() {
  clearTimeout(resyncTimer);
  resyncTimer = setTimeout(resyncRoom, Math.min(10000, 1000 * 2 ** resyncFailures));
  resyncFailures += 1;
}

function sessionExpiredMessage(msg) {
  if (msg?.reason === "not_in_room") {
    return "You are no longer in that room.";
  }
  return "That room ended. Pick a game to start a new one!";
}

// Fetch the room again and open a new stream. Quiet on failure: the status already shows it.
async function resyncRoom() {
  const code = state.roomCode;
  if (!code || !state.clientId) return;
  clearTimeout(resyncTimer);
  const attempt = ++resyncAttempt;
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(), resyncFailures ? RESYNC_TIMEOUT_MS : FIRST_RESYNC_TIMEOUT_MS);
  let data = null;
  try {
    const res = await apiFetch("/api/action", {
      method: "POST",
      body: JSON.stringify({ type: "rejoin", clientId: state.clientId, code }),
      signal: abort.signal,
    });
    if (res.ok) data = res.data;
  } catch {}
  clearTimeout(timeout);
  // A newer attempt took over, the stream came back, or the player left.
  if (attempt !== resyncAttempt || state.roomCode !== code) return;
  if (data?.type === "session_expired") {
    disconnectRoom();
    showToast(sessionExpiredMessage(data));
    return;
  }
  if (!data?.room) {
    connectionLost();
    retryResyncLater();
    return;
  }
  applyRoomState(data.room, null);
  connectSSE({ reconnect: true });
}

function checkStream() {
  if (!state.room || !state.eventSource || document.visibilityState !== "visible") return;
  if (Date.now() - streamHeardAt < STREAM_SILENT_MS) return;
  streamHeardAt = Date.now(); // give this attempt time before the next one
  resyncRoom();
}

function onVisibilityChange() {
  if (document.visibilityState !== "visible") {
    hiddenAt = Date.now();
    return;
  }
  const hiddenFor = hiddenAt ? Date.now() - hiddenAt : 0;
  hiddenAt = 0;
  if (!state.room) return;
  if (hiddenFor >= STALE_AFTER_HIDDEN_MS || state.eventSource?.readyState !== EventSource.OPEN) resyncRoom();
}

function disconnectRoom() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  connectionBack();
  state.room = null;
  state.roomCode = null;
  state.role = null;
  state.selectedGroupId = null;
  state.draftAnswer = "";
  state.pendingJoinCode = "";
  state.pendingJoinPreview = null;
  state.pendingJoinEditCode = false;
  state.pendingJoinLoading = false;
  closeLeaveModal();
  document.getElementById("end-modal")?.classList.add("hidden");
  clearRoomSession();
  render();
}

// While this page hosts a room it says so, or the server passes the room on after a while (Admin sets how long).
// A player marked as away says so too, so that a former host is shown as connected again.
function sendHostAlive() {
  if (!state.roomCode || !(state.room?.isHost || getMe()?.connected === false)) return;
  fetch("/api/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type: "host_alive", code: state.roomCode, clientId: state.clientId }),
  }).catch(() => {});
}
if (typeof setInterval === "function") {
  setInterval(sendHostAlive, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) sendHostAlive(); });
}

// Why the room has a new host, as a sentence. Empty when the server did not say.
function hostChangeReason(change) {
  if (!change) return "";
  const who = change.wasYou ? "You" : change.name || "The host screen";
  const was = change.wasYou ? "were" : "was";
  if (change.reason === "silent") return ` ${who} ${was} inactive for ${change.seconds} seconds.`;
  if (change.reason === "disconnected") return ` ${who} lost connection.`;
  if (change.reason === "left") return ` ${who} left.`;
  return "";
}

function applyRoomState(room, eventName) {
  if (room.serverTime) {
    state.clockOffsetMs = room.serverTime - Date.now();
  }
  const prevPhase = state.lastPhase;
  const prevRound = state.lastRound;
  const before = state.room;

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

  if (before && before.code === room.code && before.hostRef && before.hostRef !== room.hostRef) {
    const next = (room.players || []).find((p) => p.id === room.hostRef);
    const news = room.isHost ? "You're the host now." : next ? `${next.name} is the host now.` : "";
    if (news) showToast(news + hostChangeReason(room.hostChange), false, 7000);
  }

  if (room.isHost && !(before && before.code === room.code && before.isHost)) sendHostAlive();

  if (eventName === "player_joined") window.soundFX.join();
  if (eventName === "answer_locked") window.soundFX.lock();
  if (eventName === "round_started" || eventName === "prompt_skipped") window.soundFX.roundStart();
  if (eventName === "reveal" || eventName === "voting_started") window.soundFX.reveal();
  if (eventName === "pair_match") {
    window.soundFX.pairMatch();
    launchConfetti(90);
  }
  if (eventName === "scored") window.soundFX.scored();
  if (eventName === "game_switched") {
    state.draftAnswer = "";
    state.selectedGroupId = null;
    state.lastTickSec = null;
    closeSwitchGameModal();
    window.soundFX.join();
    showToast(`Switched to ${room.gameTitle || "new game"}! Everyone is still in.`);
  }
  if (eventName === "game_finished") {
    window.soundFX.win();
    launchConfetti(180);
  }

  render();
}
