// Codenames (English and Telugu).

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
    <section class="cn-lobby ${room.isHost ? "cn-lobby--host" : "cn-lobby--player"}">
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
                   <button type="button" class="btn btn-switch-game-pill" data-open-switch-game="true">⇄ Try Another Game</button>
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

// About how wide the longest single word on a Codenames card is, in ems, so
// the phone styles can size it to stay on one line.
function codenamesWordEms(text) {
  const letterEms = (ch) => {
    if (/[MW]/.test(ch)) return 1;
    if (/[OGQ]/.test(ch)) return 0.88;
    if (/[IJ]/.test(ch)) return 0.42;
    if (/[EFLTZ]/.test(ch)) return 0.6;
    return ch.charCodeAt(0) < 128 ? 0.74 : 1.06;
  };
  const words = String(text || "").toUpperCase().replace(/\p{M}/gu, "").split(/[\s-]+/);
  const widest = Math.max(1, ...words.map((word) => [...word].reduce((sum, ch) => sum + letterEms(ch), 0)));
  return widest.toFixed(2);
}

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
                  <button id="cn-back-lobby" class="btn btn-ghost btn-sm">Teams Lobby</button>
                  <button type="button" class="btn btn-teal btn-sm" data-open-switch-game="true">🔄 Try Another Game</button>`
               : `<span class="pill pill-round">Waiting for host...</span>`
           }
         </div>
       </div>
       ${renderAfterGame(room)}`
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
          <span class="cn-word-en" style="--cn-ems:${codenamesWordEms(card.word)}">${esc(card.word)}</span>
          ${card.telugu ? `<span class="cn-word-te" style="--cn-ems:${codenamesWordEms(card.telugu)}">${esc(card.telugu)}</span>` : ""}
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
  if (room.phase === "finished") bindAfterGameEvents(room);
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
