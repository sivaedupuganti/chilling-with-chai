// Keep One: show two numbers, secretly keep one, lowest number nobody else kept wins.

let keepOneRoundKey = "";
let keepOneDraft = [];
let keepOneChoice = 0;

function renderKeepOneRounds(room) {
  return `
    <div class="seg-group">
      <span class="field-label">Rounds</span>
      <div class="seg-buttons">
        ${[5, 7, 10]
          .map(
            (val) => `<button class="seg-btn ${(room.settings.roundCount || 7) === val ? "active" : ""}" data-round-count="${val}">${val}</button>`
          )
          .join("")}
      </div>
    </div>`;
}

function keepOneSeats(room) {
  const seats = new Map((room.keepOne?.players || []).map((s) => [s.id, s]));
  return room.players.map((p) => ({ ...p, ...(seats.get(p.id) || { shownCards: [] }) }));
}

function keepOneAvatar(p) {
  return `<div class="avatar-dot" style="background:${esc(p.color)}" aria-hidden="true">${esc(initials(p.name))}</div>`;
}

function keepOneStatus(room, label, doneText, isDone, list) {
  return `
    <div class="status-strip">
      <div class="status-header"><span>${label}</span><span>${list.filter(isDone).length} / ${list.length}</span></div>
      <div class="player-grid">
        ${list
          .map(
            (p) => `
          <div class="player-chip ${isDone(p) ? "locked" : ""} ${p.connected ? "" : "disconnected"}">
            ${keepOneAvatar(p)}
            <div class="player-meta">
              <div class="player-name">${esc(p.name)}</div>
              <div class="player-sub">${isDone(p) ? doneText : "Choosing..."}</div>
            </div>
          </div>`
          )
          .join("")}
      </div>
    </div>`;
}

// A tap can change the screen and put one of the host's buttons under the finger, so
// those ignore taps for a moment after each change. Otherwise a second tap ends the
// step, or skips the result, for the whole room.
let keepOneStep = "";
let keepOneWaitUntil = 0;
function keepOneGuard(step) {
  if (step !== keepOneStep) {
    keepOneStep = step;
    keepOneWaitUntil = Date.now() + 1500;
    setTimeout(render, 1550);
  }
  return Date.now() < keepOneWaitUntil;
}

// Only phone widths pin it: on wider screens a pinned bar does not stay on screen.
function keepOnePins(room) {
  return room.players.length > 12 && window.matchMedia("(max-width: 820px)").matches;
}

// A crowded room pins one button to the bottom of the screen: the player's own while
// they still have to tap it, and the host's after that, so the two never overlap.
function keepOneActions(room, mine, pin, label, wait = false) {
  const crowded = room.players.length > 12;
  const own = pin && crowded;
  const host = room.isHost
    ? `<div class="host-controls${crowded && !own ? " host-controls-sticky" : ""}">
        <button id="btn-reveal-now" class="btn ${own ? "btn-ghost" : "btn-gold"}" ${wait ? "disabled" : ""}>${label}</button>
      </div>`
    : "";
  return (own ? `<div class="host-controls host-controls-sticky">${mine}</div>` : "") + host;
}

function renderKeepOnePick(room) {
  const me = getMe();
  const mine = room.keepOne?.myCards || [];
  const saved = Boolean(me?.locked) && mine.length === 2;
  let own = "";
  let button = "";
  if (me && saved) {
    own = `
      <div class="locked-card">
        <div class="pill pill-round" role="status">Your cards: ${mine.join(" and ")} ✓</div>
        <p class="ko-note">Waiting for everyone else…</p>
        <button id="btn-unlock-answer" class="btn btn-ghost">Change cards</button>
      </div>`;
  } else if (me) {
    own = `
      <p class="ko-note">Pick 2 cards. Everyone will see them, then you keep 1.</p>
      <div class="ko-hand">
        ${Array.from({ length: room.keepOne?.handSize || 8 }, (_, i) => i + 1)
          .map(
            (n) => `<button class="ko-card ${keepOneDraft.includes(n) ? "ko-picked" : ""}" data-ko-card="${n}" aria-pressed="${keepOneDraft.includes(n)}">${n}</button>`
          )
          .join("")}
      </div>`;
    button = `<button id="btn-ko-show" class="btn btn-gold btn-lg" ${keepOneDraft.length === 2 ? "" : "disabled"}>Show Two Cards</button>`;
  }
  const pin = Boolean(button) && keepOnePins(room);
  const wait = keepOneGuard(`${room.code}|${room.round}|pick|${saved ? mine.join() : ""}`);
  return `
    <section class="stage-stack">
      ${renderTimerMarkup(room)}
      <h2 class="ko-title">Pick Two Cards</h2>
      ${own || `<p class="ko-note">Everyone is picking 2 cards from 1 to ${room.keepOne?.handSize || 8}.</p>`}
      ${pin ? "" : button}
      ${keepOneStatus(room, "PICKED", "Picked ✓", (p) => p.locked, room.players)}
      ${keepOneActions(room, button, pin, "Show Cards Now", wait)}
    </section>`;
}

function renderKeepOneKeep(room) {
  const me = getMe();
  const seats = keepOneSeats(room);
  const holders = seats.filter((p) => p.shownCards.length);
  const seat = me && holders.find((p) => p.id === me.id);
  let own = "";
  let button = "";
  let pin = false;
  if (seat && seat.keptCard) {
    own = `
      <div class="locked-card">
        <div class="pill pill-round" role="status">Card kept ✓</div>
        <p class="ko-note">You can still switch until everyone has kept one.</p>
      </div>`;
  }
  if (seat) {
    const chosen = keepOneChoice || seat.keptCard || 0;
    own += `
      <div class="ko-keep">
        ${seat.shownCards
          .map(
            (n) => `<button class="ko-card ko-big ${chosen === n ? "ko-picked" : ""}" data-ko-keep="${n}" aria-pressed="${chosen === n}">${n}</button>`
          )
          .join("")}
      </div>`;
    // Still to tap: nothing kept yet, or a different card is selected.
    const pending = !seat.keptCard || chosen !== seat.keptCard;
    button = `<button id="btn-ko-keep" class="btn btn-gold btn-lg" ${chosen && pending ? "" : "disabled"}>Keep This Card</button>`;
    pin = pending && keepOnePins(room);
  } else if (me) {
    own = `<p class="ko-note">You showed no cards, so you sit this round out.</p>`;
  }
  const wait = keepOneGuard(`${room.code}|${room.round}|keep|${seat?.keptCard || ""}`);
  return `
    <section class="stage-stack">
      ${renderTimerMarkup(room)}
      <h2 class="ko-title">Keep One Card</h2>
      <p class="ko-note">The lowest number that nobody else keeps wins.</p>
      ${own}
      ${pin ? "" : button}
      <div class="ko-table${holders.length > 12 ? " ko-many" : ""}">
        ${holders
          .map(
            (p) => `
          <div class="ko-seat">
            ${keepOneAvatar(p)}
            <span class="ko-name">${esc(p.name)}</span>
            <span class="ko-shown">${p.shownCards.map((n) => `<b>${n}</b>`).join("")}</span>
            <span class="ko-done">${p.keptSubmitted ? "Kept ✓" : ""}</span>
          </div>`
          )
          .join("")}
      </div>
      ${keepOneActions(room, button, pin, "Reveal Kept Cards", wait)}
    </section>`;
}

function renderKeepOneResult(room) {
  const result = room.keepOne?.result || { picks: [], winningCard: 0, winnerId: "" };
  const byId = new Map(room.players.map((p) => [p.id, p]));
  const cards = [...new Set(result.picks.map((x) => x.card))].sort((a, b) => a - b);
  const winner = byId.get(result.winnerId);
  // The winner may have left since the cards were revealed.
  const headline = result.winningCard
    ? `Lowest unique: ${result.winningCard}. ${winner ? `${esc(winner.name)} wins!` : "The winner has left."}`
    : result.picks.length
    ? "Total collision, nobody scores!"
    : "No cards were kept";
  const last = room.phase === "reveal";
  const wait = keepOneGuard(`${room.code}|${room.round}|result`);
  return `
    <section class="stage-stack">
      <div class="reveal-banner" role="status"><h2>${headline}</h2></div>
      <div class="ko-results">
        ${cards
          .map((card) => {
            const picks = result.picks.filter((x) => x.card === card);
            const won = card === result.winningCard;
            const canceled = picks[0].count > 1;
            const verdict = won ? "🏆 Wins +1" : canceled ? `✕ Canceled (picked by ${picks[0].count})` : "Unique, but not lowest";
            return `
          <div class="ko-bucket ${won ? "ko-won" : ""} ${canceled ? "ko-canceled" : ""}">
            <span class="ko-number">${card}</span>
            <div class="ko-bucket-main">
              <div class="ko-verdict">${verdict}</div>
              <div class="ko-names">${picks.map((x) => `<span>${esc(byId.get(x.playerId)?.name || "")}</span>`).join("")}</div>
            </div>
          </div>`;
          })
          .join("")}
      </div>
      ${renderLeaderboard(room)}
      <div class="host-controls${room.isHost ? " host-next" : ""}">
        ${
          room.isHost
            ? `<button id="${last ? "btn-lock-scores" : "btn-next-round"}" class="btn btn-gold btn-lg" ${wait ? "disabled" : ""}>${last ? "Show Final Scores 🏆" : "Next Round →"}</button>`
            : `<span class="pill pill-round">Waiting for host...</span>`
        }
      </div>
    </section>`;
}

function renderKeepOnePlay(room) {
  const key = `${room.code}:${room.round}:${room.phase}:${getMe()?.id || ""}`;
  if (key !== keepOneRoundKey) {
    keepOneRoundKey = key;
    keepOneChoice = 0;
    if (room.phase === "writing") keepOneDraft = [...(room.keepOne?.myCards || [])];
  }
  if (room.phase === "writing") return renderKeepOnePick(room);
  if (room.phase === "voting") return renderKeepOneKeep(room);
  if (room.phase === "finished") return renderFinished(room);
  return renderKeepOneResult(room);
}

function bindKeepOneEvents() {
  document.querySelectorAll("[data-ko-card]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const n = Number(btn.dataset.koCard);
      // A third card replaces the one picked first.
      keepOneDraft = keepOneDraft.includes(n) ? keepOneDraft.filter((x) => x !== n) : [...keepOneDraft, n].slice(-2);
      render();
    });
  });
  document.getElementById("btn-ko-show")?.addEventListener("click", () => {
    if (keepOneDraft.length === 2) sendAction({ type: "submit_answer", answer: keepOneDraft.join(",") });
  });
  document.querySelectorAll("[data-ko-keep]").forEach((btn) => {
    btn.addEventListener("click", () => {
      keepOneChoice = Number(btn.dataset.koKeep);
      render();
    });
  });
  document.getElementById("btn-ko-keep")?.addEventListener("click", () => {
    const seat = (state.room.keepOne?.players || []).find((s) => s.id === getMe()?.id);
    const card = keepOneChoice || seat?.keptCard;
    if (card) sendAction({ type: "submit_vote", entryId: String(card) });
  });
}
