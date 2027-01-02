// Room screens that most games share: lobby, writing, voting, reveal and scores.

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

function renderLeaderboard(room) {
  const topScore = room.players.length ? room.players[0].score : 0;
  const isLightning = room.template === "trivia" && Boolean(room.settings?.lightningMode);
  const target = room.template === "two-thirds" ? Math.max(12, topScore) : room.template === "most-likely" ? room.round || 1 : room.template === "keep-one" ? Math.max(3, topScore) : room.template === "hold-the-clock" ? Math.max(room.round || 1, topScore) : room.template === "mind-dial" ? Math.max(8, topScore) : room.template === "tipping-point" ? Math.max(10, topScore) : room.template === "hidden-artist" ? Math.max(10, topScore) : isLightning ? Math.max(10, topScore) : (room.settings.targetScore || 25);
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
    const ctx = typeof getClientContext === "function" ? getClientContext() : {};
    await sendAction({ type: "join_as_player", name, ...ctx });
  });
}

// A game that lost too many players stops here until others join.
function renderWaitingForPlayers(room) {
  const missing = Math.max(1, room.minPlayers - room.players.length);
  return `
    <section class="stage-stack">
      <div class="victory-card" role="status">
        <div class="crown" aria-hidden="true">⏸️</div>
        <h1 class="winner-title">Game paused</h1>
        <p class="victory-stat">Waiting for ${missing} more ${missing === 1 ? "player" : "players"}. It goes on by itself when they join.</p>
        <p class="victory-stat">Room code <strong>${esc(room.code)}</strong></p>
      </div>
      ${renderShareLinkBlock(room)}
      <p class="waiting-names">In the room: ${room.players.map((p) => esc(p.name)).join(", ") || "nobody yet"}</p>
      ${room.isHost ? `<div class="host-controls"><button type="button" class="btn btn-teal" data-open-switch-game="true">🔄 Try Another Game</button></div>` : ""}
    </section>
  `;
}

function lobbyPlayerRequirement(room) {
  const missing = (room.minPlayers || 2) - room.players.length;
  return missing > 0 ? `Need ${missing} more ${missing === 1 ? "player" : "players"}` : "";
}

function canSimulatePlayers(room) {
  return Boolean(room?.isHost && (room.isPreview || state.serverInfo?.isStaging));
}

function bindSimulatePlayersButton() {
  const btn = document.getElementById("btn-add-bots");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try {
      const res = await sendAction({ type: "add_bots", count: 2 });
      if (res?.ok) {
        const n = Number(res.addedCount || 0);
        if (n > 0) {
          showToast(`Added ${n} simulated ${n === 1 ? "player" : "players"}`);
        }
      }
    } finally {
      if (btn.isConnected) {
        const maxPlayers = Math.max(2, Number(state.room?.maxPlayers || 40));
        btn.disabled = (state.room?.players?.length || 0) >= maxPlayers;
      }
    }
  });
}

function renderHostLobby(room, { startId, startProblem, settingsLabel, settings, teams, teamsLabel = "Teams" }) {
  const me = getMe();
  const joinUrl = buildJoinUrl(room.code);
  const qrSvg = window.renderQRSvg ? window.renderQRSvg(joinUrl, 200) : "";
  const savedName = (loadSession().lastName || "").trim();
  const showSim = canSimulatePlayers(room);
  const maxPlayers = Math.max(2, Number(room.maxPlayers || 40));
  const roomFull = (room.players || []).length >= maxPlayers;
  return `
    <section class="host-lobby">
      <div class="host-lobby-heading">
        <h1><span aria-hidden="true">${esc(room.gameIcon || "🎮")}</span> ${esc(room.gameTitle || "Arcade Game")}</h1>
        <button type="button" class="btn-switch-game-pill" data-open-switch-game="true">Switch Game</button>
      </div>
      <section class="host-lobby-invite panel-card" aria-label="Invite players">
        <div class="host-lobby-qr">${qrSvg}</div>
        <div class="host-lobby-invite-info">
          <span>Room code</span>
          <strong class="host-lobby-code">${esc(room.code)}</strong>
          ${renderShareLinkBlock(room, { compact: true })}
        </div>
      </section>
      <div class="host-lobby-roster panel-card">
        <div class="host-lobby-roster-head">
          <h2>Players (${room.players.length})</h2>
          ${showSim ? `<button id="btn-add-bots" type="button" class="btn btn-ghost btn-sm"${roomFull ? " disabled" : ""}>Simulate Players</button>` : ""}
        </div>
        ${room.players.length ? `
          <ul id="host-lobby-players" class="host-lobby-players" aria-label="Players in the room" tabindex="0">
            ${room.players.map((p) => `
              <li class="host-lobby-player">
                <span class="avatar-dot" aria-hidden="true" style="background:${esc(p.color)}">${esc(initials(p.name))}</span>
                <span class="host-lobby-player-name" title="${esc(p.name)}">${esc(p.name)}${p.id === state.clientId ? " (You)" : ""}${p.connected ? "" : " (reconnecting)"}</span>
                ${p.id !== state.clientId ? `<button type="button" class="kick-btn" data-kick-id="${esc(p.id)}" aria-label="Remove ${esc(p.name)}">✕</button>` : ""}
              </li>`).join("")}
          </ul>` : ""}
        ${!me ? `
          <form id="host-join-form" class="host-lobby-join">
            <input id="host-join-name" class="text-input" aria-label="Your name" placeholder="Your name" maxlength="18" value="${esc(savedName)}" required>
            <button type="submit" class="btn btn-teal btn-sm">Join as a player</button>
          </form>` : ""}
      </div>
      ${teams ? `
        <details id="host-lobby-teams" class="host-lobby-details panel-card">
          <summary id="host-lobby-teams-summary">${esc(teamsLabel)}</summary>
          <div class="host-lobby-details-body">${teams}</div>
        </details>` : ""}
      ${settings ? `
        <details id="host-lobby-settings" class="host-lobby-details panel-card">
          <summary id="host-lobby-settings-summary">Settings<span>: ${esc(settingsLabel)}</span></summary>
          <div class="host-lobby-details-body">${settings}</div>
        </details>` : ""}
      ${typeof renderLobbyHowto === "function" ? renderLobbyHowto(room) : ""}
      <div class="host-lobby-start">
        <button type="button" id="${startId}" class="btn btn-gold btn-lg" ${startProblem ? 'disabled aria-describedby="host-lobby-start-reason"' : ""}>Start Game →</button>
        ${startProblem ? `<p id="host-lobby-start-reason">${esc(startProblem)}</p>` : ""}
      </div>
    </section>
  `;
}

function renderTeamLobby(room, me) {
  const teamIds = getTriviaTeamIds(room);
  const renderTeamCol = (team) => {
    const m = TEAM_META[team];
    const players = room.players.filter((p) => p.team === team);
    const nextTeam = teamIds[(teamIds.indexOf(team) + 1) % teamIds.length];
    const nextMeta = TEAM_META[nextTeam];
    const isMyTeam = me && me.team === team;
    return `
      <div class="${m.tint}" style="background:var(--tint-bg);border:1.5px solid var(--tint-border);border-radius:14px;padding:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
          <strong style="color:var(--tint-ink);font-size:0.9rem;">${m.icon} ${m.label} Team (${players.length})</strong>
          ${
            me
              ? `<button class="btn btn-sm" data-trivia-team="${team}" style="background:${isMyTeam ? "var(--tint-solid)" : "var(--surface)"};color:${isMyTeam ? "#fff" : "var(--tint-ink)"};border:1px solid var(--tint-border);padding:4px 10px;font-size:0.75rem;" ${isMyTeam ? "disabled" : ""}>${isMyTeam ? "Your Team ✓" : `Join ${m.label}`}</button>`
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
                  <div style="display:flex;align-items:center;gap:8px;background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:6px 8px;">
                    <div class="avatar-dot" style="width:26px;height:26px;font-size:0.68rem;background:${esc(p.color)}">${esc(initials(p.name))}</div>
                    <span style="flex:1;font-size:0.84rem;font-weight:700;color:var(--ink);">${esc(p.name)}${
                      room.settings?.scribeMode && p.teamRole === "scribe"
                        ? `<span class="tint-pill tint-violet" style="display:inline-flex;align-items:center;padding:1px 6px;border-radius:999px;font-size:0.66rem;font-weight:800;margin-left:6px;">📝 SCRIBE</span>`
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
}

function renderLobbySettings(room, isTriviaModeSwitch, isTeamBlitz) {
  const timerOptions = room.template === "cube-count"
    ? [25, 30, 45, 60, 0].map((v) => ({ v, label: v ? `${v}s` : "Off" }))
    : room.template === "hold-the-clock"
    ? [
        { v: 30, label: "30s" },
        { v: 45, label: "45s" },
        { v: 60, label: "60s" },
      ]
    : room.template === "tipping-point"
    ? [
        { v: 0, label: "Off" },
        { v: 20, label: "20s" },
        { v: 25, label: "25s" },
        { v: 30, label: "30s" },
        { v: 45, label: "45s" },
      ]
    : room.template === "hidden-artist"
    ? [
        { v: 0, label: "Off" },
        { v: 45, label: "45s" },
        { v: 60, label: "60s" },
        { v: 90, label: "90s" },
      ]
    : isTeamBlitz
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
  const melodyLanguages = room.melodyLanguages || [];
  return `
    ${melodyLanguages.length ? `
      <div class="seg-group" role="group" aria-label="Movie language">
        <span class="field-label">Movie language</span>
        <div class="seg-buttons seg-buttons-wrap">
          ${["", ...melodyLanguages].map((language) => {
            const selected = (room.settings.melodyLanguage || "") === language;
            return `<button class="seg-btn ${selected ? "active" : ""}" data-melody-language="${esc(language)}" aria-pressed="${selected}">${esc(language || "All movies")}</button>`;
          }).join("")}
        </div>
      </div>` : ""}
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
          : room.template === "two-thirds"
          ? renderTwoThirdsRounds(room)
          : room.template === "most-likely"
          ? renderMostLikelyRounds(room)
          : room.template === "keep-one"
          ? renderKeepOneRounds(room)
          : room.template === "mind-dial"
          ? renderMindDialSettings(room)
          : room.template === "hidden-artist"
          ? renderHiddenArtistSettings(room)
          : room.template === "hold-the-clock"
          ? renderHoldTheClockSettings(room)
          : room.template === "tipping-point"
          ? renderTippingPointSettings(room)
          : room.template === "cube-count"
          ? ""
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
        <span class="field-label">${isTeamBlitz ? "Turn Duration" : room.template === "hold-the-clock" ? "Bidding Window" : "Round Timer"}</span>
        <div class="seg-buttons">
          ${timerOptions
            .map(
              (opt) => `<button class="seg-btn ${room.settings.timerSeconds === opt.v ? "active" : ""}" data-timer-sec="${opt.v}">${opt.label}</button>`
            )
            .join("")}
        </div>
      </div>
      ${
        (room.themePacks || []).length
          ? `<div class="seg-group">
               <span class="field-label">Theme</span>
               <div class="seg-buttons seg-buttons-wrap">
                 ${room.themePacks
                   .map(
                     (pack) => `<button class="seg-btn ${(room.settings.themePack || "classic") === pack.id ? "active" : ""}" data-theme-pack="${esc(pack.id)}">${esc(pack.label)}</button>`
                   )
                   .join("")}
               </div>
             </div>`
          : ""
      }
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
    ${renderHostGuide(findGameRules(room), "👑 As the host, you're in charge")}
  `;
}

function lobbySettingsLabel(room, isTriviaModeSwitch) {
  if (room.template === "hold-the-clock") return holdTheClockSettingsLabel(room);
  const s = room.settings;
  const timer = s.timerSeconds ? `${s.timerSeconds}s timer` : "timer off";
  const theme = room.themePacks?.find((pack) => pack.id === (s.themePack || "classic"))?.label;
  const summary = isTriviaModeSwitch ? (s.teamMode ? "Team Blitz" : "Solo Sprint") :
    room.template === "mind-dial" ? (s.teamMode ? "2 teams" : "Free-for-All") :
    room.template === "hidden-artist" ? hiddenArtistSettingsLabel(room) :
    room.template === "tipping-point" ? `${s.roundCount || 6} rounds · Limit ${tpLimitForRoom(room)}` :
    room.melodyLanguages?.length ? (s.melodyLanguage || "All movies") :
    theme || (s.roundCount ? `${s.roundCount} rounds` :
    s.targetScore ? `${s.targetScore} points to win` : "");
  return room.template === "hidden-artist" ? summary : [timer, summary].filter(Boolean).join(", ");
}

function renderLobby(room) {
  const me = getMe();
  const isTrivia = room.template === "trivia";
  const isTriviaModeSwitch = isTrivia && Boolean(room.settings?.allowModeSwitch);
  const isTeamBlitz = isTrivia && Boolean(room.settings?.lightningMode);
  const hasTeams = (isTrivia || room.template === "mind-dial") && room.settings?.teamMode;

  if (room.isHost) {
    const mindDialTeamsMissing = room.template === "mind-dial" && hasTeams &&
      getTriviaTeamIds(room).some((team) => room.players.filter((p) => p.team === team).length < 2);
    return renderHostLobby(room, {
      startId: "btn-start-game",
      startProblem: lobbyPlayerRequirement(room) || (mindDialTeamsMissing ? "Each team needs 2 players" : ""),
      settingsLabel: lobbySettingsLabel(room, isTriviaModeSwitch),
      settings: renderLobbySettings(room, isTriviaModeSwitch, isTeamBlitz),
      teams: hasTeams && room.players.length ? renderTeamLobby(room, me) : "",
    });
  }

  const joinUrl = buildJoinUrl(room.code);
  const qrSvg = window.renderQRSvg ? window.renderQRSvg(joinUrl, 200) : "";
  return `
    <section class="lobby-grid lobby-grid--player">
      <div class="qr-card">
        <div class="qr-card-header">
          <div class="qr-game-badge">${esc(room.gameIcon || "🎮")} ${esc(room.gameTitle || "Arcade Game")}</div>
        </div>
        <div class="qr-box">${qrSvg}</div>
        <div class="qr-label">Scan QR or enter room code</div>
        <div class="room-code-huge" aria-label="Room code ${esc(room.code)}">${esc(room.code)}</div>
        ${renderShareLinkBlock(room)}
      </div>
      <div class="lobby-main">
        <div class="panel-card">
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
            <h2>Players (${room.players.length})</h2>
            <div style="display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
              ${me ? `<div class="host-playing-badge">✓ Playing as <strong>${esc(me.name)}</strong></div>` : ""}
            </div>
          </div>
          ${!me ? renderHostJoinCta(me, "Enter your name to join this game right here as a player.") : ""}
          ${hasTeams ? renderTeamLobby(room, me) : room.players.length ? `
            <div class="player-grid">
              ${room.players.map((p) => `
                <div class="player-chip ${p.connected ? "" : "disconnected"}">
                  <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                  <div class="player-meta">
                    <div class="player-name">${esc(p.name)}</div>
                    <div class="player-sub">${p.connected ? "Ready" : "Reconnecting..."}</div>
                  </div>
                </div>`).join("")}
            </div>` : `<p>Waiting for players to scan the QR code or enter <strong>${esc(room.code)}</strong>...</p>`}
        </div>
        ${typeof renderLobbyHowto === "function" ? renderLobbyHowto(room) : ""}
        <div class="panel-card lobby-waiting-card">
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
        </div>
      </div>
    </section>
  `;
}

function renderWriting(room) {
  if (room.template === "bubble-pop") {
    return renderBubbleMultiplayer(room);
  }
  const me = getMe();
  const lockedCount = room.players.filter((p) => p.locked).length;
  const totalCount = room.players.length;
  const showControls = room.isHost;
  const template = room.template || "blank-slate";
  const isLightning = template === "trivia" && Boolean(room.settings?.lightningMode);

  let promptHtml = "";
  let inputHtml = "";
  let blitzHudHtml = "";
  let blitzResultHtml = "";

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
          <span class="ss-spell-note">Spelling counts. The host can award near misses.</span>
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
        : `<form id="answer-form" class="answer-box"><input id="answer-input" class="dry-erase-input" style="text-transform:none; font-size:1.35rem;" type="text" maxlength="48" placeholder="Type your most obscure valid answer..." value="${esc(state.draftAnswer)}" autocomplete="off" autocorrect="off" spellcheck="false" /><button type="submit" class="btn btn-teal btn-lg">🚀 Lock In Launch</button></form>`;
    }
  } else if (template === "trivia") {
    const flagHtml = renderFlagHtml(room.currentPrompt, false);
    const activeTeam = room.activeTurnTeam || "";
    const activeMeta = TEAM_META[activeTeam];
    const s = room.settings || {};
    const lLog = Array.isArray(room.lightningLog) ? room.lightningLog : [];
    const activeScore = activeTeam ? Number(room.teamScores?.[activeTeam] || 0) : 0;

    if (isLightning) {
      blitzHudHtml = `
        <div class="blitz-hud">
          ${activeMeta ? `<span class="blitz-team tint-pill ${activeMeta.tint}"><span aria-hidden="true">${activeMeta.icon}</span> ${esc(activeMeta.label)} Team</span>` : ""}
          ${activeTeam ? `<span class="blitz-score">${activeScore} <span class="blitz-score-unit">pts</span></span>` : ""}
          ${renderTimerMarkup(room, "blitz-timer")}
        </div>
      `;
      if (lLog.length) {
        const lastItem = lLog[0];
        const lastResultText = lastItem.correct
          ? `✓ Right! +${lastItem.points} pts${lastItem.streakBonus ? " 🔥 Streak!" : ""}`
          : `✗ Missed! It was ${esc(lastItem.rightAnswer || "")}`;
        blitzResultHtml = `<div class="blitz-result tint-card ${lastItem.correct ? "tint-green" : "tint-red"}" role="status">${lastResultText}</div>`;
      }
      promptHtml = `${renderHostAudioCard(room, false)}<div class="cue-card cue-card-flag">${flagHtml}<div class="trivia-question-text">${esc(room.currentPrompt?.text || "")}</div></div>`;
    } else {
      const turnBanner =
        s.alternatingTurns && activeMeta
          ? `<div style="display:flex;flex-direction:column;align-items:center;gap:6px;margin-bottom:8px;">
               <span class="tint-pill ${activeMeta.tint}" style="padding:6px 14px;border-radius:999px;font-weight:800;font-size:0.82rem;letter-spacing:0.04em;">
                 ${activeMeta.icon} ${activeMeta.label.toUpperCase()} TEAM'S TURN
               </span>
             </div>`
          : "";
      promptHtml = `${turnBanner}${renderHostAudioCard(room, false)}<div class="cue-card cue-card-flag"><div class="cue-card-eyebrow">${esc(room.gameTitle)}</div>${flagHtml}<div class="trivia-question-text">${esc(room.currentPrompt?.text || "")}</div></div>`;
    }

    const options = room.currentPrompt?.options || [];
    const isWrongTurn = Boolean(me && (s.alternatingTurns || isLightning) && activeTeam && me.team !== activeTeam);
    const isNotScribe = Boolean(me && s.scribeMode && me.teamRole !== "scribe");
    const teamScribe = me && s.scribeMode
      ? room.players.find((p) => p.team === me.team && p.teamRole === "scribe")
      : null;
    const activeScribe = s.scribeMode && activeTeam
      ? room.players.find((p) => p.team === activeTeam && p.teamRole === "scribe")
      : null;
    if (me && !isWrongTurn && !isNotScribe) {
      inputHtml = `<div class="trivia-options">${options
        .map(
          (opt, idx) => `
          <button class="trivia-btn ${!isLightning && String(me.answer) === String(idx) ? "chosen" : ""}" data-trivia-idx="${idx}">
            <span class="trivia-letter">${"ABCD"[idx]}</span>
            <span class="trivia-option-text">${esc(opt)}</span>
          </button>
        `
        )
        .join("")}</div>`;
    } else {
      const waitMsg = isWrongTurn
        ? isLightning
          ? `Waiting for ${activeMeta ? activeMeta.label : "active"} Team${activeScribe ? ` (${esc(activeScribe.name)})` : ""}…`
          : `Waiting for ${activeMeta ? activeMeta.label : "active"} Team's turn...`
        : isNotScribe
        ? `Discuss with your team! Your Scribe (${teamScribe ? esc(teamScribe.name) : "assigned scribe"}) is answering.`
        : "";
      inputHtml = `${
        waitMsg
          ? `<div class="blitz-wait-note">${waitMsg}</div>`
          : ""
      }<div class="trivia-options">${options
        .map((opt, idx) => `<div class="trivia-btn" style="cursor:default;opacity:0.85;"><span class="trivia-letter">${"ABCD"[idx]}</span><span class="trivia-option-text">${esc(opt)}</span></div>`)
        .join("")}</div>`;
    }
  }

  const isLargeParty = (room.players || []).length > 12;
  const hostControlsHtml = showControls
    ? `<div class="host-controls${isLargeParty ? " host-controls-sticky" : ""}">
        <button id="btn-skip-prompt" class="btn btn-ghost">↻ Skip Card</button>
        <button id="btn-reveal-now" class="btn btn-gold">${template === "prompt-vote" ? "Start Voting" : isLightning ? "End Team Turn →" : "Reveal Answers Now"}</button>
      </div>`
    : "";

  const statusStripHtml = isLightning
    ? ""
    : `<div class="status-strip">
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
      </div>`;

  return `
    <section class="stage-stack${isLightning ? " stage-stack--blitz" : ""}">
      ${
        isLightning
          ? blitzHudHtml
          : `${room.teamScores ? renderTeamScoreBanner(room) : ""}${renderTimerMarkup(room)}`
      }
      ${promptHtml}
      ${inputHtml}
      ${blitzResultHtml}
      ${statusStripHtml}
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
      ${renderTimerMarkup(room)}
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
        room.isHost
          ? `<div class="host-controls"><button id="btn-reveal-now" class="btn btn-gold">Finish Voting &amp; Score →</button></div>`
          : ""
      }
    </section>
  `;
}

function renderReveal(room) {
  if (room.template === "starshot") {
    return renderStarshotReveal(room);
  }
  const playerMap = Object.fromEntries(room.players.map((p) => [p.id, p]));
  const template = room.template || "blank-slate";
  const groups = template === "blank-slate"
    ? [...room.groups].sort((a, b) => b.points - a.points || b.playerIds.length - a.playerIds.length)
    : room.groups;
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
        ${room.gameId === "great-minds" && template === "blank-slate" ? `<p class="great-minds-scoring-rule">${blankSlateScoringRule(room)}</p>` : ""}
        <p>${canEditGroups ? "Auto spell-check is on. Tap two cards to merge similar words, or ✕ to split, then award points." : "Let's see how everyone answered!"}</p>
      </div>
      ${mergeBannerHtml}
      <div class="groups-grid${template === "blank-slate" ? " groups-grid--word-match" : ""}">
        ${groups
          .map((g, i) => {
            const count = g.playerIds.length;
            const isTrivia = template === "trivia";
            const cls = isTrivia
              ? g.isCorrect
                ? "pair"
                : "unique"
              : g.points > 0
              ? (count === 2 ? "pair" : "crowd")
              : "unique";
            const badge = isTrivia
              ? g.isCorrect
                ? `✓ CORRECT (+${g.points || 2})`
                : "✗ 0 PTS"
              : g.points > 0
              ? `+${g.points} EACH`
              : "0 PTS";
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
      <div class="host-controls${room.isHost ? " host-next" : ""}">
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
    !document.getElementById("switch-game-modal")?.classList.contains("hidden") ||
    !document.getElementById("leave-modal")?.classList.contains("hidden") ||
    window.ChaiFeedback?.isDrawerOpen?.();
  if (modalOpen) return;

  if (e.key === "Escape" && state.room.phase === "reveal" && state.selectedGroupId) {
    e.preventDefault();
    state.selectedGroupId = null;
    render();
    return;
  }

  if (e.key === "Enter" && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey) {
    const active = document.activeElement;
    const tag = (active?.tagName || "").toUpperCase();
    if (["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A", "SUMMARY"].includes(tag) ||
        active?.isContentEditable || active?.closest(".qb-results")) {
      return;
    }
    if (state.room.phase === "reveal" && !state.selectedGroupId) {
      document.getElementById("btn-lock-scores")?.click();
    } else if (state.room.phase === "scored") {
      document.getElementById("btn-next-round")?.click();
    }
  }
});

// Quick Bluff: who wrote what and how it did. The server sends writers and votes only after voting.
function renderVoteResults(room) {
  const entries = [...(room.voteEntries || [])].sort((a, b) => b.votes - a.votes);
  if (!entries.length) return { winners: "", others: "" };
  const names = Object.fromEntries(room.players.map((p) => [p.id, p]));
  const top = entries[0].votes;
  const winners = [];
  const others = [];
  for (const e of entries) {
    const writer = names[e.playerId];
    const won = top > 0 && e.votes === top;
    const row = `
      <li class="qb-result${won ? " qb-result-win" : ""}">
        <div class="qb-result-text">${won ? `<span class="qb-result-badge">Round winner</span>` : ""}"${esc(e.text)}"</div>
        <div class="qb-result-meta">
          <span><span class="mini-dot" style="background:${esc(writer?.color || "#94a3b8")}"></span> by <strong>${esc(writer?.name || "a player who left")}</strong></span>
          <span>${e.votes} vote${e.votes === 1 ? "" : "s"}${e.votes ? ` · +${e.votes * 2}` : ""}</span>
        </div>
      </li>`;
    (won ? winners : others).push(row);
  }
  return {
    winners: winners.length
      ? `<ol id="qb-winner-list" class="qb-results qb-winners" tabindex="0" aria-label="Round winners">${winners.join("")}</ol>`
      : `<p class="qb-no-votes">No votes this round</p>`,
    others: others.length
      ? `<details id="qb-other-answers" class="all-scores">
          <summary id="qb-other-answers-toggle">${winners.length ? "Other answers" : "Answers"} (${others.length})</summary>
          <ol id="qb-answer-list" class="qb-results" tabindex="0" aria-label="Answer results">${others.join("")}</ol>
        </details>`
      : "",
  };
}

// The page is redrawn on every room update, so remember whether this viewer opened "Scores".
// The redraw itself keeps the answer list's scroll place.
function bindVoteResults() {
  const scores = document.getElementById("qb-scores");
  scores?.querySelector("summary").addEventListener("click", () => {
    state.qbScoresOpen = !scores.open;
  });
}

function renderQuickBluffScored(room) {
  // Once opened or closed by hand, "Scores" stays that way through this result's room updates.
  const open = state.qbScoresOpen ?? window.matchMedia("(min-width: 900px)").matches;
  const results = renderVoteResults(room);
  return `
    <section class="stage-stack">
      <div class="reveal-banner">
        <div class="pill pill-code" style="margin-bottom:8px;">Round ${room.round} Complete</div>
        <h2>${esc(room.currentPrompt?.text || "The answers")}</h2>
      </div>
      ${results.winners}
      <div class="host-controls${room.isHost ? " host-next" : ""}">
        ${room.isHost ? `<button id="btn-next-round" class="btn btn-gold btn-lg">Next Round →</button>` : `<span class="pill pill-round">Waiting for host...</span>`}
      </div>
      ${results.others}
      <details id="qb-scores" class="all-scores" ${open ? "open" : ""}>
        <summary>Scores</summary>
        ${renderLeaderboard(room)}
      </details>
    </section>
  `;
}

function renderScored(room) {
  if (room.template === "prompt-vote") return renderQuickBluffScored(room);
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
      <div class="host-controls${room.isHost ? " host-next" : ""}">
        ${room.isHost ? `<button id="btn-next-round" class="btn btn-gold btn-lg">${esc(nextBtnText)}</button>` : `<span class="pill pill-round">Waiting for host...</span>`}
      </div>
    </section>
  `;
}

function bindRoomEvents(phase) {
  // A new round forgets "Scores", so its result opens short, on the winner.
  if (phase !== "scored" && phase !== "finished") state.qbScoresOpen = null;
  if (phase !== "writing" && phase !== "reveal") {
    stopHostAudio();
    hostAudioLastPromptKey = "";
  }
  if ((phase === "writing" || phase === "reveal") && state.room?.isHost && state.room?.currentPrompt?.audioUrl) {
    const pr = state.room.currentPrompt;
    const play = () => playHostAudio(pr.audioUrl, pr.clipSeconds);
    document.getElementById("btn-host-audio-play")?.addEventListener("click", play);
    document.getElementById("btn-host-audio-stop")?.addEventListener("click", () => stopHostAudio("stopped"));
    paintHostAudioCard();
    const promptKey = `${state.room.code}:${state.room.round}:${pr.id || pr.audioUrl}`;
    if (phase === "writing" && hostAudioLastPromptKey !== promptKey) {
      hostAudioLastPromptKey = promptKey;
      play();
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
    bindTeamLobbyEvents();
    if (state.room?.template === "hidden-artist" && typeof bindHiddenArtistLobbyEvents === "function") {
      bindHiddenArtistLobbyEvents();
    }
    document.querySelectorAll("[data-target-score]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", targetScore: Number(btn.dataset.targetScore) }));
    });
    document.querySelectorAll("[data-round-count]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", roundCount: Number(btn.dataset.roundCount) }));
    });
    document.querySelectorAll("[data-htc-bank]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", timeBankSeconds: Number(btn.dataset.htcBank) }));
    });
    document.querySelectorAll("[data-timer-sec]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", timerSeconds: Number(btn.dataset.timerSec) }));
    });
    document.querySelectorAll("[data-melody-language]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", melodyLanguage: btn.dataset.melodyLanguage }));
    });
    document.querySelectorAll("[data-theme-pack]").forEach((btn) => {
      btn.addEventListener("click", () => sendAction({ type: "update_settings", themePack: btn.dataset.themePack }));
    });
    document.querySelectorAll("[data-live-val]").forEach((btn) => {
      btn.addEventListener("click", () =>
        sendAction({ type: "update_settings", liveValidation: btn.dataset.liveVal === "true" })
      );
    });
    bindSimulatePlayersButton();
    document.getElementById("btn-start-game")?.addEventListener("click", () => {
      window.soundFX.init();
      primeHostAudio(state.room);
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
    document.getElementById("btn-skip-prompt")?.addEventListener("click", () => {
      primeHostAudio(state.room);
      sendAction({ type: "skip_prompt" });
    });
    document.getElementById("btn-reveal-now")?.addEventListener("click", () => sendAction({ type: "reveal_now" }));
  }

  if (state.room?.template === "most-likely") bindMostLikelyEvents(state.room);
  if (state.room?.template === "keep-one" && (phase === "writing" || phase === "voting")) bindKeepOneEvents();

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

  if (phase === "scored" || phase === "finished") bindVoteResults();

  if (phase === "scored") {
    document.getElementById("btn-next-round")?.addEventListener("click", () => {
      primeHostAudio(state.room);
      sendAction({ type: "next_round" });
    });
  }

  if (phase === "finished") {
    const finishedRoom = state.room;
    bindAfterGameEvents(finishedRoom);
    document.getElementById("btn-play-again")?.addEventListener("click", () => {
      const ctx = typeof getClientContext === "function" ? getClientContext() : {};
      sendAction({ type: "reset_game", ...ctx });
    });
  }
}
