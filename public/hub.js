// Arcade Hub, join links and invites.

// Short card copy and rounded estimates for matches played with default settings.
const HUB_GAME_CARD_DETAILS = {
  "great-minds": { description: "Fill in the blank and match your friends.", minutes: 10 },
  "starshot": { description: "Name the rarest answer to fly farthest.", minutes: 5 },
  "melody-movie-maestro": { description: "Hear a song and guess the movie.", minutes: 10 },
  "trivia-showdown": { description: "Race to answer trivia solo or in teams.", minutes: 5 },
  "flag-quest": { description: "Match each flag to its country.", minutes: 5 },
  "quick-bluff": { description: "Write funny answers and vote for a favorite.", minutes: 5 },
  "english-codenames": { description: "Use one-word clues to find your team's words.", minutes: 15 },
  "telugu-codenames": { description: "Use Telugu clues to find your team's words.", minutes: 15 },
  "imposter-word": { description: "Give a clue and spot the player who's bluffing.", minutes: 10 },
  "most-likely-to": { description: "Vote for the friend who fits each prompt.", minutes: 5 },
  "keep-one": { description: "Keep the lowest number that nobody else keeps.", minutes: 6 },
  "mind-dial": { description: "Use a clue to dial in the hidden spot.", minutes: 10 },
  "hidden-artist": { description: "Draw a secret word while friends guess live.", minutes: 10 },
};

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
  return `${base}/?room=${encodeURIComponent(code)}&utm_source=invite`;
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

function renderShareLinkBlock(room, { compact = false } = {}) {
  const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";
  const joinUrl = buildJoinUrl(room.code);
  const shortUrl = displayJoinUrl(joinUrl);
  const inviteText = buildInviteMessage(room);
  const whatsappHref = `https://wa.me/?text=${encodeURIComponent(inviteText)}`;
  if (compact) {
    return `
      <div class="host-lobby-share">
        <a id="btn-share-whatsapp" class="btn btn-whatsapp btn-sm" href="${esc(whatsappHref)}" target="_blank" rel="noopener noreferrer">WhatsApp</a>
        <button id="btn-copy-link" type="button" class="btn btn-ghost btn-sm" data-copy-join-link="true">Copy link</button>
        ${canShare ? `<button id="btn-share-link" type="button" class="btn btn-ghost btn-sm">Share</button>` : ""}
      </div>`;
  }
  return `
    <div class="share-link-box">
      <div class="share-link-label">Invite friends &amp; family in 1 tap</div>
      <button type="button" class="join-url-pill join-url-pill-btn" data-copy-join-link="true" title="Click to copy join link">
        <span class="join-url-text">${esc(shortUrl)}</span>
        <span class="join-url-copy-hint" aria-hidden="true">Copy</span>
      </button>
      <div class="share-link-actions">
        <button id="btn-copy-link" type="button" class="btn btn-teal btn-sm" data-copy-join-link="true">🔗 Copy Join Link</button>
        <a id="btn-share-whatsapp" class="btn btn-whatsapp btn-sm" href="${esc(whatsappHref)}" target="_blank" rel="noopener noreferrer">WhatsApp</a>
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
      <p class="privacy-link"><a href="/privacy" target="_blank" rel="noopener">Privacy</a></p>
    </section>
  `;
}

const NEWS_DAYS = 14;

function renderNewsLine(news = typeof CHAI_NEWS === "object" ? CHAI_NEWS : null, now = Date.now()) {
  if (!news?.text || !news.href) return "";
  const age = now - Date.parse(`${news.date}T00:00:00Z`);
  // A day of slack so that hosts east of UTC see news on the day it ships.
  if (!(age > -86400000 && age < NEWS_DAYS * 86400000)) return "";
  return `<a class="news-line" href="${esc(news.href)}"><span>New this week: ${esc(news.text)}</span></a>`;
}

function renderArcadeHub() {
  if (state.pendingJoinCode) {
    return renderJoinByLinkView();
  }
  const saved = loadSession();
  const defaultName = saved.lastName || "";
  const starterGameId = "great-minds";
  const starterIndex = state.arcadeGames.findIndex(game => game.id === starterGameId);

  return `
    <section class="arcade-hub">
      <div class="arcade-hero">
        <div>
          <h1>CHILLING WITH <span>CHAI</span></h1>
          <p>Free party games on one shared screen. Everyone plays on their phone, with no app or sign-up.</p>
          <button id="btn-hero-host" type="button" class="btn btn-gold btn-lg hero-host-button">🎮 Host a Game</button>
          ${renderNewsLine()}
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

      <a class="daily-banner" href="/daily">
        <span class="daily-banner-icon" aria-hidden="true">🚀</span>
        <span><strong>Today's Shooting Stars</strong><span>On your own? Three quick prompts, new every day.</span></span>
        <span class="daily-banner-go">Play →</span>
      </a>

      <div class="arcade-ranking-bar">
        <div class="arcade-ranking-title">🔥 Popular Party Games</div>
        <span class="arcade-ranking-meta">Popularity ranks update daily</span>
      </div>

      <div id="arcade-games-grid" class="games-grid">
        ${state.arcadeGames
          .map((g) => {
            const accent = g.themeColors?.accent || "#4F46E5";
            const card = HUB_GAME_CARD_DETAILS[g.id];
            return `
              <article class="game-card" style="--card-accent:${esc(accent)}">
                <div class="game-card-top">
                  <div class="game-card-top-left">
                    <span class="game-icon">${esc(g.icon)}</span>
                    ${g.id === starterGameId ? '<span class="game-start-badge">Start here</span>' : ""}
                  </div>
                </div>
                <h3>${esc(g.title)}</h3>
                <p class="game-card-description">${esc(card?.description || g.tagline)}</p>
                <div class="game-meta-row">
                  <span>${g.minPlayers}–${g.maxPlayers} players</span>
                  ${card?.minutes ? `<span>about ${card.minutes} min</span>` : ""}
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
          .reduce((orderedCards, card, index) => {
            if (index === starterIndex) orderedCards.unshift(card);
            else orderedCards.push(card);
            return orderedCards;
          }, [])
          .join("")}
        <article id="card-feedback-hub" class="game-card create-game-card" role="button" tabindex="0" aria-label="Help me improve Chilling with Chai">
          <div class="game-card-top">
            <span class="create-icon-pill" aria-hidden="true">💬</span>
            <span class="create-badge">Feedback</span>
          </div>
          <h3>Help Me Improve</h3>
          <p>Suggest a new game, ask for a feature, or flag a bug.</p>
          <div class="create-card-steps">
            <span>Ideas</span><span>•</span><span>Bugs</span><span>•</span><span>1-Tap Upvote</span>
          </div>
          <div class="game-card-actions" style="margin-top:auto;">
            <span class="create-card-cta">Share an Idea or Bug →</span>
          </div>
        </article>
      </div>
      <p class="privacy-link"><a href="/privacy">Privacy</a></p>
    </section>
  `;
}

function bindArcadeEvents() {
  const openFeedbackHub = () => {
    clearPendingJoin();
    state.view = "feedback";
    render();
  };
  document.getElementById("card-feedback-hub")?.addEventListener("click", openFeedbackHub);
  document.getElementById("card-feedback-hub")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openFeedbackHub();
    }
  });
  document.getElementById("btn-hero-host")?.addEventListener("click", () => {
    const grid = document.getElementById("arcade-games-grid");
    if (!grid) return;
    const headerHeight = document.getElementById("topbar")?.offsetHeight || 0;
    window.scrollBy({
      top: grid.getBoundingClientRect().top - headerHeight,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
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
    const ctx = typeof getClientContext === "function" ? getClientContext() : {};
    const data = await sendAction({ type: "join_room", code, name, attribution: getAttribution(), ...ctx });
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
      const ctx = typeof getClientContext === "function" ? getClientContext() : {};
      const fromDaily = typeof consumeDailyOrigin === "function" ? consumeDailyOrigin() : false;
      const data = await sendAction({ type: "create_room", gameId, attribution: getAttribution(), fromDaily, ...ctx });
      if (data && data.code) {
        state.roomCode = data.code;
        state.role = "host";
        saveSession({ roomCode: data.code, role: "host", clientId: state.clientId });
        connectSSE();
      }
    });
  });
}
