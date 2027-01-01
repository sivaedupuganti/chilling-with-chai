// How-to-play, leave and switch-game dialogs.

const MATCH_POINTS_RULE = "Earn 1 point for each other player who matches your answer.";
const LEGACY_BLANK_SLATE_RULES = {
  pairs: "Two matching players earn 3 points each. Groups of 3 or more earn 1 each.",
  herd: "Players in the largest matching group earn 1 point each. If the largest groups tie, nobody scores.",
};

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
    ],
    host: [
      "Change an answer's rarity tier on the results screen when the group disagrees with it. The points follow.",
      "Turn the live fact-check on or off in the lobby.",
      "Skip a card or end a round early.",
    ],
  },
  {
    key: "imposter-word",
    match: (id, tpl) => id === "imposter-word" || tpl === "imposter",
    icon: "🤫",
    badgeClass: "badge-coral",
    title: "Imposter Word",
    summary: "Everyone gets the secret word except the Imposter! Give 1-word clues, vote out the faker, and beware the last-chance guess.",
    details: [
      "<strong>Multi-Device + TV:</strong> Every player joins on their own phone; the shared TV/Host screen stays 100% spoiler-free.",
      "<strong>Clue Round:</strong> Go around the room giving <strong>1-word clues</strong>. Once the active speaker posts a clue, the turn moves automatically to the next player.",
      "<strong>Timed Voting:</strong> Configure a voting timer (minimum <strong>30s</strong>) in the lobby. Votes are kept private until the round ends or the timer expires.",
      "<strong>Last-Chance Steal:</strong> If caught, the Imposter gets <strong>one guess</strong> at the Secret Word to steal the win (+4 pts)!",
    ],
    host: [
      "Pick the word pack, the number of Imposters, the hint and both timers in the lobby.",
      "Move to the next speaker, start the vote, or reveal the votes early.",
    ],
  },
  {
    key: "codenames",
    match: (id, tpl) => id === "english-codenames" || id === "telugu-codenames" || tpl === "codenames",
    icon: "🕵️",
    badgeClass: "badge-teal",
    title: "Code Rush (English & తెలుగు)",
    summary: "Split into Red & Blue teams. One Spymaster sees the color key and gives clues while Operatives tap matching words on the board.",
    details: [
      "<strong>Spymaster role:</strong> Sees the full 5×5 color key (keep your screen hidden!) and gives a <strong>one-word clue + number</strong>.",
      "<strong>Operative role:</strong> Discusses and taps words matching the clue (up to clue count + 1 guesses, or End Turn anytime).",
      "<strong>Win / Loss:</strong> First team to reveal all of their team's words wins. Tapping the <strong>☠ Assassin</strong> card ends the game immediately!",
    ],
    host: [
      "Shuffle the teams and assign roles in the lobby.",
      "End a team's turn, or deal a new board when the game is over.",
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
    host: [
      "Choose Solo Sprint or Team Blitz, the timer and how the game is won.",
      "In Team Blitz, move players between teams, shuffle them and pick each team's Scribe.",
      "Skip a card or end a round early.",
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
    host: [
      "Set the points to win and the timer in the lobby.",
      "Skip a card or end a round early.",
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
    host: [
      "Keep your screen's sound on: songs play only there. You can replay or stop them.",
      "Set the points to win and the timer in the lobby.",
      "Skip a card or end a round early.",
    ],
  },
  {
    key: "great-minds",
    match: (id, tpl) => id === "great-minds" || id === "word-blitz" || tpl === "blank-slate",
    icon: "🧠",
    badgeClass: "badge-card",
    title: "Think Alike",
    summary: `Fill in the blank. ${MATCH_POINTS_RULE}`,
    details: ["Write one word in secret. Small typos can still match."],
    host: [
      "On the reveal screen, tap two cards to merge similar answers, or tap ✕ to split a player off.",
      "Tap <strong>Award Points</strong> to add the points to each player's score.",
      "Skip a card or end a round early.",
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
    host: [
      "Set the points to win and the timer in the lobby.",
      "Skip a card or end a round early.",
    ],
  },
  {
    key: "keep-one",
    match: (id, tpl) => id === "keep-one" || tpl === "keep-one",
    icon: "🃏",
    badgeClass: "badge-coral",
    title: "Keep One",
    summary: "Show two numbers, then secretly keep one. The lowest number that nobody else kept scores +1.",
    details: [
      "<strong>Show two:</strong> Everyone picks two numbers in secret, then the TV shows them all.",
      "<strong>Keep one:</strong> Secretly keep one of your two. A number kept by two or more players is canceled.",
      "<strong>Scoring:</strong> The lowest number left wins <strong>+1</strong>. The most points after the last round wins.",
    ],
    host: [
      "Pick the number of rounds and the timer in the lobby.",
      "Show the cards or reveal early when everyone is ready.",
    ],
  },
  {
    key: "most-likely-to",
    match: (id, tpl) => id === "most-likely-to" || tpl === "most-likely",
    icon: "🏆",
    badgeClass: "badge-coral",
    title: "Most Likely To",
    summary: "Secretly pick the player each question fits best. Picking the room's favorite earns +1, and the favorite wins a funny title.",
    details: [
      "<strong>Secret votes:</strong> Pick anyone on your own phone, also yourself. The screens show how many votes each player got, never who voted for whom.",
      "<strong>Scoring:</strong> Everyone who picked the most-voted player gets <strong>+1</strong>. In a tie, picking any of the tied players counts, and they share the title.",
      "<strong>Scores wait until the end:</strong> A new point would show who you voted for, so until then you see only your own.",
    ],
    host: [
      "Pick the number of rounds, the timer and the theme in the lobby.",
      "Skip a question that does not fit your group, or show the votes early.",
    ],
  },
  {
    key: "mind-dial",
    match: (id, tpl) => id === "mind-dial" || tpl === "mind-dial",
    icon: "🎯",
    badgeClass: "badge-card",
    title: "Mind Dial",
    summary: "One player sees a secret spot between two opposites and gives a clue. Everyone else turns a dial to where the clue belongs.",
    details: [
      "<strong>The clue:</strong> Type it, or say it out loud. No numbers, and none of the words on the card.",
      "<strong>Scoring:</strong> Bullseye <strong>+4</strong>, close <strong>+3</strong>, near <strong>+2</strong>. The clue giver earns the average of everyone's points.",
      "<strong>2 Teams:</strong> Teams take turns. A team's needle is the middle of its players' dials and earns the points. The other team steals <strong>+1</strong> if its needle is closer.",
    ],
    host: [
      "Pick free-for-all or two teams, the number of rounds, the timer and the theme in the lobby. Two teams need at least 2 players each.",
      "The timer starts when the clue is out. If the clue giver is stuck or away, skip the card or let someone else give the clue.",
    ],
  },
  {
    key: "hidden-artist",
    match: (id, tpl) => id === "hidden-artist" || tpl === "hidden-artist",
    icon: "🎨",
    badgeClass: "badge-card",
    title: "Hidden Artist",
    summary: "One player picks a secret word and draws it live while everyone else guesses on their phone.",
    details: [
      "<strong>The artist:</strong> Pick 1 of 3 secret words and draw it with your finger. Only you see the word until the round ends.",
      "<strong>Guessing:</strong> Type guesses on your phone. Close guesses give a private <strong>Almost!</strong> hint that nobody else sees.",
      "<strong>Scoring:</strong> Faster right guesses earn more points (4–10), and the artist earns points (up to +10) as people solve it.",
    ],
    host: [
      "Pick rounds (1× or 2× each, or fixed), Easy/Harder words, timer, and theme in the lobby.",
      "Use <strong>Skip Word</strong>, <strong>Clear Drawing</strong>, or <strong>Reveal Word</strong> anytime during a round.",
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
    host: [
      "Set the words to win in the lobby.",
    ],
  },
];

function blankSlateScoringRule(room) {
  const scoring = room.gameId === "great-minds" ? room.settings?.greatMindsScoring : "pairs";
  return LEGACY_BLANK_SLATE_RULES[scoring] || MATCH_POINTS_RULE;
}

function findGameRules(room) {
  const entry = GAME_RULES_CATALOG.find((g) => g.match(room.gameId || "", room.template || "")) || null;
  if (entry?.key !== "great-minds") return entry;
  return { ...entry, summary: `Fill in the blank. ${blankSlateScoringRule(room)}` };
}

// What the host can do in this game. Used in the lobby and in How to Play.
function renderHostGuide(entry, title) {
  if (!entry) return "";
  return `
    <div class="host-guide">
      <strong>${title}</strong>
      <ul class="rule-detail-list">${entry.host.map((line) => `<li>${line}</li>`).join("")}</ul>
    </div>`;
}

// The one "How to play" line in the lobby. It stays closed until somebody taps it.
function renderLobbyHowto(room) {
  const entry = findGameRules(room);
  const pictures = entry ? renderHowto(entry.key, "lobby", room.gameId) : "";
  if (!pictures) return "";
  return `
    <details id="lobby-howto" class="host-lobby-details panel-card">
      <summary id="lobby-howto-summary">How to play</summary>
      <div class="host-lobby-details-body">${pictures}</div>
    </details>`;
}

function renderRulesModal() {
  const titleEl = document.getElementById("rules-title");
  const bodyEl = document.getElementById("rules-modal-body");
  if (!bodyEl) return;

  let activeEntry = null;
  let activeTitle = "";
  let modeNote = "";

  if (state.room) {
    activeEntry = findGameRules(state.room);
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

  const tipHtml = `<p class="rule-tip"><strong>Have an idea or spotted a bug?</strong> Open the room menu and choose <strong>Help improve</strong> anytime mid-game, without interrupting your round.</p>`;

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
        ${renderHowto(activeEntry.key, "rules", state.room?.gameId || state.customFrameGame?.id || "")}
        <details class="rule-full"${renderHowto(activeEntry.key, "rules") ? "" : " open"}>
          <summary>All the rules</summary>
          <p class="rule-active-summary">${activeEntry.summary}</p>
          ${modeNote ? `<div class="rule-mode-callout">${modeNote}</div>` : ""}
          <ul class="rule-detail-list">
            ${activeEntry.details.map((d) => `<li>${d}</li>`).join("")}
          </ul>
          ${renderHostGuide(activeEntry, state.room?.isHost ? "👑 You're the host" : "👑 What the host can do")}
        </details>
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

let leaveModalOpener = null;

function openLeaveModal(opener) {
  const modal = document.getElementById("leave-modal");
  if (!state.room || !modal) return;
  leaveModalOpener = opener;
  updateLeaveModal();
  modal.classList.remove("hidden");
  document.getElementById("btn-stay")?.focus();
}

function closeLeaveModal() {
  const modal = document.getElementById("leave-modal");
  if (!modal || modal.classList.contains("hidden")) return;
  modal.classList.add("hidden");
  leaveModalOpener?.focus?.();
  leaveModalOpener = null;
}

// Players come and go while the question is open, so this also runs on every room update.
function updateLeaveModal() {
  const text = document.getElementById("leave-text");
  if (!text || !state.room) return;
  const others = (state.room.players || []).filter((p) => p.connected && p.id !== state.clientId);
  text.textContent = !state.room.isHost
    ? "The game goes on without you."
    : others.length
    ? "You're the host. The game goes on without you."
    : "Nobody else is playing right now.";
  const row = document.getElementById("leave-next");
  const select = document.getElementById("leave-next-host");
  if (!row || !select) return;
  row.classList.toggle("hidden", !state.room.isHost || !others.length);
  // Keep the host's choice through room updates; the first player is the choice until then.
  const chosen = select.value;
  select.innerHTML = state.room.isHost
    ? others.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")
    : "";
  if (others.some((p) => p.id === chosen)) select.value = chosen;
}

function closeSwitchGameModal() {
  document.getElementById("switch-game-modal")?.classList.add("hidden");
}

async function openSwitchGameModal() {
  if (!state.room || !state.room.isHost) return;
  const modal = document.getElementById("switch-game-modal");
  const listEl = document.getElementById("switch-game-list");
  if (!modal || !listEl) return;

  modal.classList.remove("hidden");
  if (!state.arcadeGames || state.arcadeGames.length === 0) {
    listEl.innerHTML = `<div class="switch-game-empty">Loading games…</div>`;
    await loadArcadeGames();
  }
  const currentId = state.room.gameId || "";
  const games = (state.arcadeGames || []).filter(
    (g) => g.id !== currentId && g.template && g.template !== "bubble-pop"
  );
  if (!games.length) {
    listEl.innerHTML = `<div class="switch-game-empty">No other multiplayer games are available right now.</div>`;
    return;
  }
  listEl.innerHTML = games
    .map(
      (g) => `
        <button type="button" class="switch-game-card" data-switch-game-id="${esc(g.id)}">
          <span class="switch-game-icon" aria-hidden="true">${esc(g.icon || "🎮")}</span>
          <span class="switch-game-meta">
            <span class="switch-game-name">${esc(g.title)}</span>
            <span class="switch-game-tagline">${esc(g.tagline || "")}</span>
            <span class="switch-game-cap">Up to ${esc(g.maxPlayers || 40)} players</span>
          </span>
        </button>
      `
    )
    .join("");
}

async function submitSwitchGame(gameId, btnEl) {
  if (!state.roomCode || !state.clientId) return;
  const listEl = document.getElementById("switch-game-list");
  listEl?.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
    const { ok, data } = await apiFetch(
      `/api/rooms/${encodeURIComponent(state.roomCode)}/switch-game`,
      {
        method: "POST",
        body: JSON.stringify({ clientId: state.clientId, gameId }),
      }
    );
    if (!ok) {
      showToast(data?.message || data?.error || "Could not switch game.", true);
      listEl?.querySelectorAll("button").forEach((b) => { b.disabled = false; });
      if (btnEl) btnEl.disabled = false;
      return;
    }
    closeSwitchGameModal();
    if (data && data.room) {
      applyRoomState(data.room, "game_switched");
    }
  } catch {
    showToast("Connection hiccup — could not switch game.", true);
    if (btnEl) btnEl.disabled = false;
    listEl?.querySelectorAll("button").forEach((b) => { b.disabled = false; });
  }
}
