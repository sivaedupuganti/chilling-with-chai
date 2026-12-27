// Most Likely To: secretly pick a player, see the totals, collect titles.

let mostLikelyChangingVote = false;
let mostLikelyCardKey = "";

function renderMostLikelyRounds(room) {
  return `
    <div class="seg-group">
      <span class="field-label">Rounds</span>
      <div class="seg-buttons">
        ${[5, 10, 15, 20]
          .map(
            (val) => `<button class="seg-btn ${(room.settings.roundCount || 10) === val ? "active" : ""}" data-round-count="${val}">${val}</button>`
          )
          .join("")}
      </div>
    </div>`;
}

function mostLikelyNames(list) {
  const names = list.map((p) => `<strong>${esc(p.name)}</strong>`);
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function renderMostLikelyPrompt(room) {
  return `
    <div class="cue-card ml-prompt">
      <div class="cue-card-eyebrow">Round ${room.round} of ${Math.max(room.round, room.mostLikely?.totalRounds || 0)}</div>
      <h2>${esc(room.currentPrompt?.text || "")}</h2>
    </div>`;
}

function renderMostLikelyVote(room) {
  const me = getMe();
  const cardKey = `${room.code}:${room.round}:${room.currentPrompt?.id}`;
  if (cardKey !== mostLikelyCardKey) {
    mostLikelyCardKey = cardKey;
    mostLikelyChangingVote = false;
  }
  const voted = Boolean(me && room.mostLikely?.myVote);
  let mine = "";
  if (voted && !mostLikelyChangingVote) {
    // The pick itself stays off the screen: a neighbor, or the whole room on a TV, could read it.
    mine = `
      <div class="locked-card">
        <div class="pill pill-round" role="status">Vote saved ✓</div>
        <p class="ml-note">Your pick stays secret. Waiting for everyone else…</p>
        <button id="btn-ml-change" class="btn btn-ghost btn-sm">Change my vote</button>
      </div>`;
  } else if (me) {
    mine = `
      <p class="ml-note">Tap a player. Nobody will see who you picked.</p>
      <div class="ml-pick-grid">
        ${room.players
          .map(
            (p) => `
          <button class="ml-pick" data-ml-pick="${esc(p.id)}">
            <span class="avatar-dot" style="background:${esc(p.color)}" aria-hidden="true">${esc(initials(p.name))}</span>
            <span class="ml-pick-name">${esc(p.name)}${p.id === me.id ? " (you)" : ""}</span>
          </button>`
          )
          .join("")}
      </div>`;
  }
  const votedCount = room.players.filter((p) => p.locked).length;
  return `
    <section class="stage-stack">
      ${
        room.roundEndsAt
          ? `<div class="timer-wrap"><div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div><div id="timer-num" class="timer-num">${room.settings.timerSeconds}s</div></div>`
          : ""
      }
      ${renderMostLikelyPrompt(room)}
      ${mine}
      <div class="status-strip">
        <div class="status-header"><span>VOTED</span><span>${votedCount} / ${room.players.length}</span></div>
        <div class="player-grid">
          ${room.players
            .map(
              (p) => `
            <div class="player-chip ${p.locked ? "locked" : ""} ${p.connected ? "" : "disconnected"}">
              <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
              <div class="player-meta">
                <div class="player-name">${esc(p.name)}</div>
                <div class="player-sub">${p.locked ? "Voted ✓" : "Choosing..."}</div>
              </div>
            </div>`
            )
            .join("")}
        </div>
      </div>
      ${
        room.isHost
          ? `<div class="host-controls${room.players.length > 12 ? " host-controls-sticky" : ""}">
              <button id="btn-skip-prompt" class="btn btn-ghost">↻ Skip Question</button>
              <button id="btn-reveal-now" class="btn btn-gold">Show Votes Now</button>
            </div>`
          : ""
      }
    </section>`;
}

function renderMostLikelyResult(room) {
  const me = getMe();
  const result = room.mostLikely?.result || { votesCast: 0, topIds: [], totals: [] };
  const top = result.totals.filter((t) => result.topIds.includes(t.playerId));
  const title = room.currentPrompt?.title || "";
  const topVotes = top[0]?.votes || 0;
  const votesLabel = (n) => `${n} ${n === 1 ? "vote" : "votes"}`;
  let headline;
  let explain;
  if (!top.length) {
    headline = "Not enough votes";
    explain = "It takes at least two votes to pick someone, so nobody's vote is given away. No points this round.";
  } else if (top.length > 1) {
    headline = "It's a tie!";
    explain = `${top.length > 6 ? `<strong>${top.length} players</strong>` : mostLikelyNames(top)} got ${votesLabel(topVotes)} each. They share the title, and everyone who picked any of them gets <strong>+1</strong>.`;
  } else {
    headline = `The room chose ${esc(top[0].name)}!`;
    explain = `${votesLabel(topVotes)}. Everyone who picked ${mostLikelyNames(top)} gets <strong>+1</strong>.`;
  }
  let mine = "";
  if (me && !room.isHost) {
    mine = `<div class="ml-mine ${me.lastDelta ? "ml-mine-win" : ""}" role="status">${
      me.lastDelta ? "🎉 You picked the room's favorite: +1" : "No point for you this time"
    }<span>Only you can see this. You have ${me.score} ${me.score === 1 ? "point" : "points"}.</span></div>`;
  }
  const last = room.phase === "reveal";
  return `
    <section class="stage-stack">
      ${renderMostLikelyPrompt(room)}
      <div class="reveal-banner">
        <h2>${headline}</h2>
        ${top.length && title ? `<div class="ml-title-pill">🏅 ${esc(title)}</div>` : ""}
        <p>${explain}</p>
      </div>
      ${mine}
      ${
        result.totals.length
          ? `<div class="ml-totals">
              ${result.totals
                .map(
                  (t) => `
                <div class="ml-total ${result.topIds.includes(t.playerId) ? "ml-total-top" : ""}">
                  <div class="avatar-dot" style="background:${esc(t.color)}" aria-hidden="true">${esc(initials(t.name))}</div>
                  <div class="ml-total-main">
                    <div class="ml-total-name">${esc(t.name)}</div>
                    <div class="ml-bar"><div style="width:${Math.round((t.votes / topVotes) * 100)}%"></div></div>
                  </div>
                  <div class="ml-total-votes">${votesLabel(t.votes)}</div>
                </div>`
                )
                .join("")}
            </div>`
          : ""
      }
      <p class="ml-note">${result.votesCast} of ${room.players.length} voted. Scores stay secret until the end, because a new point would show who you picked.</p>
      <div class="host-controls">
        ${
          room.isHost
            ? `<button id="${last ? "btn-lock-scores" : "btn-next-round"}" class="btn btn-gold btn-lg">${last ? "Show Scores & Titles 🏆" : "Next Question →"}</button>`
            : `<span class="pill pill-round">Waiting for host...</span>`
        }
      </div>
    </section>`;
}

function renderMostLikelyTitles(room) {
  return `
    <div class="ml-titles">
      <h2>Tonight's Titles</h2>
      <div class="ml-titles-grid">
        ${(room.mostLikely?.titles || [])
          .map(
            (p) => `
          <div class="ml-title-card">
            <div class="ml-title-head">
              <div class="avatar-dot" style="background:${esc(p.color)}" aria-hidden="true">${esc(initials(p.name))}</div>
              <strong>${esc(p.name)}</strong>
            </div>
            ${
              p.titles.length
                ? p.titles.map((t) => `<div class="ml-title-pill" title="${esc(t.text)}">🏅 ${esc(t.title)}</div>`).join("")
                : `<div class="ml-title-pill">✨ Full of Surprises</div>`
            }
          </div>`
          )
          .join("")}
      </div>
    </div>`;
}

function renderMostLikelyPlay(room) {
  if (room.phase === "writing") return renderMostLikelyVote(room);
  if (room.phase === "finished") return renderFinished(room);
  return renderMostLikelyResult(room);
}

function bindMostLikelyEvents(room) {
  if (room.phase !== "writing") return;
  document.querySelectorAll("[data-ml-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      mostLikelyChangingVote = false;
      sendAction({ type: "submit_answer", answer: btn.dataset.mlPick });
    });
  });
  document.getElementById("btn-ml-change")?.addEventListener("click", () => {
    mostLikelyChangingVote = true;
    render();
  });
}
