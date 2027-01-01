// Starts the page: URLs, which screen to show, and page-wide events. Loaded last.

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
let lastScreen = "";

function render() {
  updateTopbar();
  syncUrl();
  const root = document.getElementById("view-root");
  if (!root) return;

  // Room updates redraw the screen while people type and scroll in it. Put back what they had,
  // but only on the same screen: a new round starts empty.
  const { code, phase, round, gameId } = state.room || {};
  const screen = state.room ? [code, gameId, phase, round].join("|") : "";
  const restore = screen && screen === lastScreen ? captureViewState(root) : null;
  // A Quick Bluff result opens on the winner, not where the voting was scrolled to.
  const newResult = screen !== lastScreen && state.room?.template === "prompt-vote" && (phase === "scored" || phase === "finished");
  lastScreen = screen;
  renderView(root);
  if (restore) restore();
  syncTimerDisplay();
  if (newResult) window.scrollTo({ top: 0, behavior: "instant" });
}

function captureViewState(root) {
  // Fields the player changed. An untouched field keeps following the room.
  const fields = [...root.querySelectorAll("input[id], textarea[id], select[id]")]
    .filter((el) =>
      el.tagName === "SELECT"
        ? [...el.options].some((o) => o.selected !== o.defaultSelected) && el.selectedIndex > -1
        : el.value !== el.defaultValue
    )
    .map((el) => [el, el.value]);
  const active = root.contains(document.activeElement) && document.activeElement.id ? document.activeElement : null;
  const selection = active && "selectionStart" in active ? [active.selectionStart, active.selectionEnd, active.selectionDirection] : null;
  const page = [window.scrollX, window.scrollY];
  const disclosures = [...root.querySelectorAll("details[id][open]")].map((el) => el.id);
  // Scrolled boxes have no ids, so remember each one by its class and position among those.
  const boxes = [...root.querySelectorAll("[class]")]
    .filter((el) => el.scrollTop || el.scrollLeft)
    .map((el) => [el, el.className, [...root.getElementsByClassName(el.className)].indexOf(el), el.scrollTop, el.scrollLeft]);

  return () => {
    for (const id of disclosures) {
      const details = document.getElementById(id);
      if (details) details.open = true;
    }
    for (const [old, value] of fields) {
      const el = document.getElementById(old.id);
      // The room has a newer value, for example the clue as it was just accepted.
      if (el && el !== old && el.defaultValue === old.defaultValue) el.value = value;
    }
    for (const [old, className, index, top, left] of boxes) {
      const el = root.getElementsByClassName(className)[index];
      if (el && el !== old) {
        el.scrollTop = top;
        el.scrollLeft = left;
      }
    }
    const next = active && document.getElementById(active.id);
    if (next && next !== active) {
      next.focus({ preventScroll: true });
      if (selection && selection[0] !== null) {
        try { next.setSelectionRange(...selection); } catch {}
      }
    }
    if (window.scrollX !== page[0] || window.scrollY !== page[1]) {
      window.scrollTo({ left: page[0], top: page[1], behavior: "instant" });
    }
  };
}

function renderView(root) {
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
    if (state.room.template === "starshot" && phase === "reveal" && !state.room.waitingForPlayers) {
      const ssKey = `${state.room.code}:${state.room.round}`;
      const existingCanvas = document.getElementById("starshot-canvas");
      if (existingCanvas && activeStarshotLaunch && activeStarshotKey === ssKey && activeStarshotLaunch.canvas === existingCanvas) {
        activeStarshotLaunch.setResults(state.room.starshotResults || [], { fromPad: false });
        const listEl = document.getElementById("ss-results-list");
        if (listEl) {
          updateStarshotResultCards(listEl);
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
    if (state.room.waitingForPlayers) {
      root.innerHTML = renderWaitingForPlayers(state.room);
      bindShareLinkEvents(state.room);
      return;
    }
    if (state.room.template === "codenames") {
      if (phase === "lobby") root.innerHTML = renderCodenamesLobby(state.room);
      else root.innerHTML = renderCodenamesPlay(state.room);
      bindCodenamesEvents(state.room);
      return;
    }
    if (state.room.template === "imposter") {
      if (phase === "lobby") root.innerHTML = renderImposterLobby(state.room);
      else root.innerHTML = renderImposterPlay(state.room);
      bindImposterEvents(state.room);
      return;
    }
    if (state.room.template === "mind-dial" && phase !== "lobby" && phase !== "finished") {
      mountMindDial(root, state.room);
      return;
    }
    if (state.room.template === "hidden-artist" && phase !== "lobby" && phase !== "finished") {
      mountHiddenArtist(root, state.room);
      return;
    }
    if (state.room.template === "most-likely" && phase !== "lobby") root.innerHTML = renderMostLikelyPlay(state.room);
    else if (state.room.template === "keep-one" && phase !== "lobby") root.innerHTML = renderKeepOnePlay(state.room);
    else if (phase === "lobby") root.innerHTML = renderLobby(state.room);
    else if (phase === "writing") root.innerHTML = renderWriting(state.room);
    else if (phase === "voting") root.innerHTML = renderVoting(state.room);
    else if (phase === "reveal") root.innerHTML = renderReveal(state.room);
    else if (phase === "scored") root.innerHTML = renderScored(state.room);
    else if (phase === "finished") root.innerHTML = renderFinished(state.room);
    bindRoomEvents(phase);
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

function bindGlobalEvents() {
  const rulesModal = document.getElementById("rules-modal");
  const renameModal = document.getElementById("rename-modal");
  const renameInput = document.getElementById("rename-input");
  const menuBtn = document.getElementById("btn-room-menu");
  const menuActions = document.getElementById("room-menu-actions");

  function closeRoomMenu(restoreFocus = false) {
    if (menuBtn?.getAttribute("aria-expanded") !== "true") return false;
    menuBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) menuBtn.focus();
    return true;
  }

  function closeMenuModal(modal) {
    if (!modal || modal.classList.contains("hidden")) return;
    modal.classList.add("hidden");
    if (state.room) menuBtn?.focus();
  }

  function isInRoomMenu(target) {
    return menuBtn?.contains(target) || menuActions?.contains(target);
  }

  menuBtn?.addEventListener("click", () => {
    if (!closeRoomMenu()) menuBtn.setAttribute("aria-expanded", "true");
  });
  document.addEventListener("click", (e) => {
    if (!isInRoomMenu(e.target)) closeRoomMenu();
  });
  document.addEventListener("focusout", (e) => {
    if (e.relatedTarget && !isInRoomMenu(e.relatedTarget)) closeRoomMenu();
  });

  document.getElementById("btn-home")?.addEventListener("click", (event) => {
    if (state.room) {
      openLeaveModal(event.currentTarget);
      return;
    }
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
    closeRoomMenu(true);
    window.ChaiFeedback?.openDrawer();
  });

  document.getElementById("btn-rules")?.addEventListener("click", () => {
    const fromMenu = closeRoomMenu(true);
    renderRulesModal();
    rulesModal?.classList.remove("hidden");
    if (fromMenu) rulesModal?.querySelector("button[data-close-modal]")?.focus();
  });
  rulesModal?.querySelectorAll("[data-close-modal]").forEach((el) => el.addEventListener("click", () => closeMenuModal(rulesModal)));

  document.getElementById("btn-edit-name")?.addEventListener("click", () => {
    const me = getMe();
    if (!me || !renameModal || !renameInput) return;
    closeRoomMenu(true);
    renameInput.value = me.name;
    renameModal.classList.remove("hidden");
    setTimeout(() => { renameInput.focus(); renameInput.select(); }, 20);
  });
  renameModal?.querySelectorAll("[data-close-rename]").forEach((el) => el.addEventListener("click", () => closeMenuModal(renameModal)));
  document.getElementById("rename-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const newName = (renameInput?.value || "").trim();
    if (!newName) return showToast("Enter a valid name.", true);
    const res = await sendAction({ type: "rename_player", name: newName });
    if (res && res.ok) {
      saveSession({ lastName: newName });
      closeMenuModal(renameModal);
      showToast(`Renamed to ${newName}`);
    }
  });

  const switchGameModal = document.getElementById("switch-game-modal");
  const switchGameList = document.getElementById("switch-game-list");
  switchGameModal?.querySelectorAll("[data-close-switch-game]").forEach((el) =>
    el.addEventListener("click", () => closeSwitchGameModal())
  );
  document.addEventListener("click", (e) => {
    const openBtn = e.target.closest?.("[data-open-switch-game]");
    if (openBtn) {
      e.preventDefault();
      openSwitchGameModal();
      return;
    }
    const nextBtn = e.target.closest?.("[data-next-game]");
    if (nextBtn) {
      nextBtn.disabled = true;
      submitSwitchGame(nextBtn.getAttribute("data-next-game"), nextBtn);
      return;
    }
    const pickBtn = e.target.closest?.("[data-switch-game-id]");
    if (pickBtn) {
      const gameId = pickBtn.getAttribute("data-switch-game-id");
      if (gameId) submitSwitchGame(gameId, pickBtn);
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

  document.getElementById("btn-reconnect")?.addEventListener("click", resyncRoom);
  document.addEventListener("visibilitychange", onVisibilityChange);
  setInterval(checkStream, 2000);
  window.addEventListener("offline", connectionLost);
  window.addEventListener("online", () => {
    if (state.room) resyncRoom();
  });

  document.getElementById("btn-mute")?.addEventListener("click", () => {
    state.muted = !state.muted;
    window.soundFX.setMuted(state.muted);
    saveSession({ muted: state.muted });
    updateTopbar();
  });

  const endModal = document.getElementById("end-modal");
  document.getElementById("btn-end-game")?.addEventListener("click", () => {
    closeRoomMenu(true);
    endModal?.classList.remove("hidden");
    endModal?.querySelector("button[data-close-end].btn")?.focus();
  });
  endModal?.querySelectorAll("[data-close-end]").forEach((el) => el.addEventListener("click", () => closeMenuModal(endModal)));
  document.getElementById("btn-confirm-end")?.addEventListener("click", async () => {
    closeMenuModal(endModal);
    await sendAction({ type: "end_game" });
  });

  document.getElementById("btn-leave")?.addEventListener("click", (event) => {
    closeRoomMenu();
    openLeaveModal(event.currentTarget);
  });
  document.querySelectorAll("[data-close-leave]").forEach((el) => el.addEventListener("click", closeLeaveModal));
  document.getElementById("btn-confirm-leave")?.addEventListener("click", async () => {
    const nextHost = document.getElementById("leave-next-host")?.value;
    closeLeaveModal();
    await sendAction(nextHost ? { type: "leave_room", playerId: nextHost } : { type: "leave_room" });
    disconnectRoom();
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (closeRoomMenu(true)) {
        e.preventDefault();
        return;
      }
      closeMenuModal(rulesModal);
      closeMenuModal(renameModal);
      closeSwitchGameModal();
      closeLeaveModal();
      closeMenuModal(endModal);
    }
  });
}

async function init() {
  applyTheme(getPreferredTheme(), false);
  const saved = loadSession();
  state.clientId = saved.clientId || genId();
  state.muted = Boolean(saved.muted);
  window.soundFX.setMuted(state.muted);
  saveSession({ clientId: state.clientId });

  trackSessionVisit();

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
