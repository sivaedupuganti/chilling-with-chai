// Mind Dial: one clue, one secret spot between two opposites, and a dial on every phone.

const MD_CENTER = { x: 200, y: 200 };
const MD_RADIUS = 180;

let mindDialKey = "";
let mindDialValue = 50;
let mindDialShowSecret = false;

// --- Dial drawing: 0 is the left end, 100 the right end ---
function mindDialPoint(value, radius) {
  const angle = Math.PI * (1 - Math.max(0, Math.min(100, value)) / 100);
  return { x: MD_CENTER.x + radius * Math.cos(angle), y: MD_CENTER.y - radius * Math.sin(angle) };
}

function mindDialXY(value, radius) {
  const p = mindDialPoint(value, radius);
  return `${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
}

function mindDialWedge(from, to, className) {
  const r = MD_RADIUS;
  return `<path class="${className}" d="M ${MD_CENTER.x} ${MD_CENTER.y} L ${mindDialXY(from, r)} A ${r} ${r} 0 0 1 ${mindDialXY(to, r)} Z" />`;
}

function mindDialTicks() {
  const ticks = [10, 20, 30, 40, 50, 60, 70, 80, 90].map((at) => `M ${mindDialXY(at, MD_RADIUS)} L ${mindDialXY(at, MD_RADIUS - (at === 50 ? 20 : 11))}`);
  return `<path class="md-ticks" d="${ticks.join(" ")}" />`;
}

function mindDialZones(room, target) {
  const zones = [...(room.mindDial?.zones || [])].sort((a, b) => b.limit - a.limit);
  const wedges = zones.map((z) => mindDialWedge(target - z.limit, target + z.limit, `md-zone md-zone-${z.name}`));
  const labels = [];
  zones.forEach((z, i) => {
    const inner = zones[i + 1]?.limit || 0;
    const middle = inner ? (z.limit + inner) / 2 : 0;
    (middle ? [target - middle, target + middle] : [target]).forEach((at) => {
      if (at < 1.5 || at > 98.5) return;
      const p = mindDialPoint(at, MD_RADIUS - 14);
      labels.push(`<text class="md-zone-label" x="${p.x.toFixed(1)}" y="${(p.y + 4).toFixed(1)}">${z.points}</text>`);
    });
  });
  return `<g class="md-zones">${wedges.join("")}${labels.join("")}</g>`;
}

function mindDialPins(pins) {
  // Pins that point almost the same way sit at different distances from the center.
  const lanes = [141, 115, 90, 66, 44];
  const lastInLane = lanes.map(() => -100);
  return [...pins]
    .sort((a, b) => a.value - b.value)
    .map((pin) => {
      const free = lanes.findIndex((radius, i) => pin.value - lastInLane[i] >= 1000 / radius);
      const lane = free >= 0 ? free : lastInLane.indexOf(Math.min(...lastInLane));
      lastInLane[lane] = pin.value;
      const p = mindDialPoint(pin.value, lanes[lane]);
      return `
        <g class="md-pin">
          <path d="M ${p.x.toFixed(1)} ${p.y.toFixed(1)} L ${mindDialXY(pin.value, MD_RADIUS)}" />
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="12" fill="${esc(pin.color)}" />
          <text x="${p.x.toFixed(1)}" y="${(p.y + 3.5).toFixed(1)}">${esc(initials(pin.name))}</text>
        </g>`;
    })
    .join("");
}

function mindDialNeedle(value, className) {
  const tip = mindDialPoint(value, MD_RADIUS - 8);
  return `<g class="md-needle ${className}"><line x1="${MD_CENTER.x}" y1="${MD_CENTER.y}" x2="${tip.x.toFixed(1)}" y2="${tip.y.toFixed(1)}" /><circle cx="${tip.x.toFixed(1)}" cy="${tip.y.toFixed(1)}" r="13" /></g>`;
}

function renderMindDialSvg(room, { target = null, inner = "", interactive = false, label = "" } = {}) {
  const card = room.currentPrompt || {};
  const a11y = interactive
    ? `id="md-dial" role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${mindDialValue}" aria-label="Dial from ${esc(card.left)} to ${esc(card.right)}"`
    : `role="img" aria-label="${esc(label || `Dial from ${card.left} to ${card.right}`)}"`;
  return `
    <div class="md-dial-wrap">
      <svg class="md-dial ${interactive ? "md-dial-live" : ""}" viewBox="0 0 400 214" ${a11y}>
        ${mindDialWedge(0, 100, "md-face")}
        ${mindDialTicks()}
        ${target === null ? "" : mindDialZones(room, target)}
        ${inner}
        <circle class="md-hub" cx="${MD_CENTER.x}" cy="${MD_CENTER.y}" r="12" />
      </svg>
      <div class="md-poles"><span>${esc(card.left || "")}</span><span>${esc(card.right || "")}</span></div>
    </div>`;
}

// --- Lobby ---
function renderMindDialSettings(room) {
  const s = room.settings || {};
  return `
    <div class="seg-group">
      <span class="field-label">Play Mode</span>
      <div class="seg-buttons">
        <button class="seg-btn ${s.teamMode ? "" : "active"}" data-trivia-play-mode="solo">Free-for-All</button>
        <button class="seg-btn ${s.teamMode ? "active" : ""}" data-trivia-play-mode="team">2 Teams</button>
      </div>
    </div>
    <div class="seg-group">
      <span class="field-label">Rounds</span>
      <div class="seg-buttons">
        ${[4, 8, 12, 16]
          .map((val) => `<button class="seg-btn ${(s.roundCount || 8) === val ? "active" : ""}" data-round-count="${val}">${val}</button>`)
          .join("")}
      </div>
    </div>`;
}

// --- Play screens ---
function mindDialRole(room) {
  const me = getMe();
  if (!me) return "watcher";
  return room.mindDial?.clueGiverId === me.id ? "giver" : "dialer";
}

function renderMindDialTurn(room) {
  const md = room.mindDial || {};
  const meta = TEAM_META[md.team];
  if (!meta) return "";
  const other = TEAM_META[md.team === "red" ? "blue" : "red"];
  return `<span class="tint-pill ${meta.tint} md-turn">${meta.icon} ${meta.label} team's turn · ${other.label} can steal a point</span>`;
}

function renderMindDialClue(room) {
  const md = room.mindDial || {};
  const name = `<strong>${esc(md.clueGiverName || "The clue giver")}</strong>`;
  if (md.step === "clue") {
    return `<div class="cue-card md-clue"><div class="cue-card-eyebrow">Round ${room.round}</div><p>${name} sees the secret spot and is thinking of a clue…</p></div>`;
  }
  return `
    <div class="cue-card md-clue">
      <div class="cue-card-eyebrow">${name}'s clue</div>
      ${md.clue ? `<h2>${esc(md.clue)}</h2>` : `<h2>🗣️ Said out loud</h2>`}
    </div>`;
}

function renderMindDialSecret(room) {
  // The host's screen is often the TV, so the spot shows there only after a tap.
  if (room.isHost && !mindDialShowSecret) {
    return `
      <div class="locked-card">
        <strong>It's your turn to give the clue.</strong>
        <p class="md-note">Make sure nobody else can see this screen.</p>
        <button id="btn-md-secret" class="btn btn-teal">👁️ Show the secret spot</button>
      </div>`;
  }
  const spot = room.mindDial?.secretTarget;
  return `
    ${renderMindDialSvg(room, { target: spot, label: `The secret spot is at ${spot} of 100` })}
    ${room.isHost ? `<button id="btn-md-secret" class="btn btn-ghost btn-sm">🙈 Hide it</button>` : ""}`;
}

function renderMindDialGiver(room) {
  if (room.mindDial?.step !== "clue") {
    return `
      ${renderMindDialClue(room)}
      ${renderMindDialSecret(room)}
      <p class="md-note">Only you know the spot. No more hints while the others turn their dials!</p>`;
  }
  return `
    <p class="md-note"><strong>You give the clue.</strong> Name something that belongs right at the colored spot. No numbers, and none of the words on the card.</p>
    ${renderMindDialSecret(room)}
    <form id="md-clue-form" class="answer-box">
      <input id="md-clue-input" class="dry-erase-input md-clue-input" type="text" maxlength="60" placeholder="Your clue..." aria-label="Your clue" autocomplete="off" />
      <button type="submit" class="btn btn-teal btn-lg">Give Clue</button>
    </form>
    <div class="host-controls">
      <button id="btn-md-aloud" class="btn btn-ghost btn-sm">🗣️ I said it out loud</button>
      <button id="btn-md-new-card" class="btn btn-ghost btn-sm">↻ Different card</button>
    </div>`;
}

function renderMindDialDialer(room) {
  const me = getMe();
  if (me.locked) {
    return `
      ${renderMindDialSvg(room, { inner: mindDialNeedle(mindDialValue, ""), label: "Your dial" })}
      <div class="locked-card">
        <div class="pill pill-round" role="status">Locked in ✓</div>
        <button id="btn-md-change" class="btn btn-ghost btn-sm">Change my dial</button>
      </div>`;
  }
  return `
    ${renderMindDialSvg(room, { inner: mindDialNeedle(mindDialValue, ""), interactive: true })}
    <p class="md-note">Drag the dial to where the clue belongs.</p>
    <button id="btn-md-lock" class="btn btn-teal btn-lg">Lock It In</button>`;
}

function renderMindDialWriting(room) {
  const role = mindDialRole(room);
  const waiting = room.mindDial?.step === "clue";
  let body;
  if (role === "giver") {
    body = renderMindDialGiver(room);
  } else {
    body = `${renderMindDialClue(room)}${role === "dialer" && !waiting ? renderMindDialDialer(room) : renderMindDialSvg(room)}`;
  }
  return `
    ${
      room.roundEndsAt
        ? `<div class="timer-wrap"><div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div><div id="timer-num" class="timer-num">${room.settings.timerSeconds}s</div></div>`
        : ""
    }
    ${renderMindDialTurn(room)}
    ${body}`;
}

function renderMindDialWritingSide(room) {
  const md = room.mindDial || {};
  const waiting = md.step === "clue";
  const dialers = room.players.filter((p) => p.id !== md.clueGiverId);
  return `
    ${
      waiting
        ? ""
        : `<div class="status-strip">
            <div class="status-header"><span>LOCKED IN</span><span>${dialers.filter((p) => p.locked).length} / ${dialers.length}</span></div>
            <div class="player-grid">
              ${dialers
                .map(
                  (p) => `
                <div class="player-chip ${p.locked ? "locked" : ""} ${p.connected ? "" : "disconnected"}">
                  <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                  <div class="player-meta">
                    <div class="player-name">${esc(p.name)}${md.team ? renderTeamBadge(p.team) : ""}</div>
                    <div class="player-sub">${p.locked ? "Locked in ✓" : "Turning the dial..."}</div>
                  </div>
                </div>`
                )
                .join("")}
            </div>
          </div>`
    }
    ${
      room.isHost
        ? `<div class="host-controls${dialers.length > 12 && !waiting ? " host-controls-sticky" : ""}">
            <button id="btn-md-skip" class="btn btn-ghost">↻ Skip Card</button>
            ${
              waiting
                ? `<button id="btn-md-pass" class="btn btn-ghost">Someone Else Gives the Clue</button>`
                : `<button id="btn-md-reveal" class="btn btn-gold">Reveal Now</button>`
            }
          </div>`
        : ""
    }`;
}

function renderMindDialResult(room) {
  const md = room.mindDial || {};
  const result = md.result || { target: 50, pins: [], needles: [], clueGiverBonus: 0 };
  const me = getMe();
  const myPin = me && result.pins.find((p) => p.playerId === me.id);
  const zoneName = (points) => ({ 4: "Bullseye!", 3: "So close!", 2: "Near!" })[points] || "Far away";
  const needles = result.needles
    .map((n) => mindDialNeedle(n.value, `md-needle-team ${TEAM_META[n.team].tint}`))
    .join("");

  let summary;
  if (!result.pins.length) {
    summary = "Nobody turned the dial this time.";
  } else if (md.team) {
    const active = result.needles.find((n) => n.team === md.team);
    const steal = result.needles.find((n) => n.team !== md.team && n.points > 0);
    summary = `${active ? `${TEAM_META[md.team].label}: ${zoneName(active.points)} <strong>+${active.points}</strong>.` : `${TEAM_META[md.team].label} did not turn the dial.`}${
      steal ? ` ${TEAM_META[steal.team].label} was closer and steals <strong>+1</strong>.` : ""
    }`;
  } else {
    const bulls = result.pins.filter((p) => p.points === 4);
    const first = bulls.length ? bulls : result.pins.slice(0, 1);
    const names = first.length > 4 ? `<strong>${first.length} players</strong>` : first.map((p) => `<strong>${esc(p.name)}</strong>`).join(", ");
    summary = `${bulls.length ? `Bullseye for ${names}!` : `Closest: ${names}.`} ${esc(md.clueGiverName || "The clue giver")} gets <strong>+${result.clueGiverBonus}</strong>, the average of everyone's points.`;
  }

  let mine = "";
  if (myPin) {
    const away = Math.abs(myPin.value - result.target);
    mine = `<div class="md-mine ${myPin.points ? "md-mine-win" : ""}" role="status">${zoneName(myPin.points)} ${away ? `You were ${away} away` : "Right on the spot"}${md.team ? "." : `: +${myPin.points}`}</div>`;
  } else if (me && me.id === md.clueGiverId && !md.team) {
    mine = `<div class="md-mine ${result.clueGiverBonus ? "md-mine-win" : ""}" role="status">Your clue earned you +${result.clueGiverBonus}</div>`;
  }

  return `
    ${renderMindDialTurn(room)}
    ${renderMindDialClue(room)}
    <div class="md-reveal">
      ${renderMindDialSvg(room, {
        target: result.target,
        inner: `<path class="md-curtain" d="M ${MD_CENTER.x} ${MD_CENTER.y} L ${mindDialXY(0, MD_RADIUS)} A ${MD_RADIUS} ${MD_RADIUS} 0 0 1 ${mindDialXY(100, MD_RADIUS)} Z" /><g class="md-pins">${needles}${mindDialPins(result.pins)}</g>`,
        label: `The secret spot was at ${result.target} of 100`,
      })}
      <div class="md-reveal-text">
        <p class="md-summary">${summary}</p>
        ${mine}
      </div>
    </div>`;
}

function renderMindDialResultSide(room) {
  const last = room.phase === "reveal";
  return `
    ${room.teamScores ? renderTeamScoreBanner(room) : renderLeaderboard(room)}
    <div class="host-controls">
      ${
        room.isHost
          ? `<button id="btn-md-next" class="btn btn-gold btn-lg">${last ? "Show Final Scores 🏆" : "Next Round →"}</button>`
          : `<span class="pill pill-round">Waiting for host...</span>`
      }
    </div>`;
}

// A room update must not interrupt a finger on the dial or a half-typed clue, so the main part is
// drawn again only when this player's step changes.
function mountMindDial(root, room) {
  const me = getMe();
  const md = room.mindDial || {};
  const writing = room.phase === "writing";
  const cardKey = [room.code, room.round, room.currentPrompt?.id, md.clueGiverId].join(":");
  const key = [cardKey, room.phase, md.step, mindDialRole(room), Boolean(me?.locked), room.isHost, mindDialShowSecret, md.clueGiverName].join(":");
  if (!mindDialKey.startsWith(`${cardKey}:`)) {
    mindDialValue = 50;
    if (mindDialShowSecret) {
      mindDialShowSecret = false;
      mindDialKey = "";
      return mountMindDial(root, room);
    }
  }
  if (writing && me?.answer && !document.getElementById("md-dial")) mindDialValue = Number(me.answer);

  if (mindDialKey !== key || !document.getElementById("md-main")) {
    const typedClue = document.getElementById("md-clue-input")?.value || "";
    const sameCard = mindDialKey.startsWith(`${cardKey}:`);
    mindDialKey = key;
    root.innerHTML = `
      <section class="stage-stack">
        <div id="md-main" class="stage-stack">${writing ? renderMindDialWriting(room) : renderMindDialResult(room)}</div>
        <div id="md-side" class="stage-stack ${writing ? "" : "md-after-reveal"}"></div>
      </section>`;
    const input = document.getElementById("md-clue-input");
    if (input && sameCard) input.value = typedClue;
    bindMindDialMain();
  }
  document.getElementById("md-side").innerHTML = writing ? renderMindDialWritingSide(room) : renderMindDialResultSide(room);
  bindMindDialSide(room);
}

function paintMindDialNeedle(dial) {
  const tip = mindDialPoint(mindDialValue, MD_RADIUS - 8);
  const line = dial.querySelector(".md-needle line");
  const knob = dial.querySelector(".md-needle circle");
  line.setAttribute("x2", tip.x);
  line.setAttribute("y2", tip.y);
  knob.setAttribute("cx", tip.x);
  knob.setAttribute("cy", tip.y);
  dial.setAttribute("aria-valuenow", Math.round(mindDialValue));
}

function bindMindDialDrag(dial) {
  const save = () => sendAction({ type: "md_set_dial", value: Math.round(mindDialValue) });
  const follow = (e) => {
    const box = dial.getBoundingClientRect();
    const scale = 400 / box.width;
    const x = (e.clientX - box.left) * scale - MD_CENTER.x;
    const y = MD_CENTER.y - (e.clientY - box.top) * scale;
    // Below the dial, stay at the nearer end.
    mindDialValue = y <= 0 ? (x < 0 ? 0 : 100) : 100 * (1 - Math.atan2(y, x) / Math.PI);
    paintMindDialNeedle(dial);
  };
  let dragging = false;
  dial.addEventListener("pointerdown", (e) => {
    dragging = true;
    dial.setPointerCapture(e.pointerId);
    follow(e);
  });
  dial.addEventListener("pointermove", (e) => {
    if (dragging) follow(e);
  });
  ["pointerup", "pointercancel"].forEach((type) =>
    dial.addEventListener(type, () => {
      if (dragging) save();
      dragging = false;
    })
  );
  dial.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -10, PageUp: 10, Home: -100, End: 100 }[e.key];
    if (!step) return;
    e.preventDefault();
    mindDialValue = Math.max(0, Math.min(100, Math.round(mindDialValue) + step));
    paintMindDialNeedle(dial);
  });
  dial.addEventListener("blur", () => {
    if (!dragging) save();
  });
}

function bindMindDialMain() {
  const on = (id, handler) => document.getElementById(id)?.addEventListener("click", handler);
  const dial = document.getElementById("md-dial");
  if (dial) bindMindDialDrag(dial);
  on("btn-md-lock", () => sendAction({ type: "submit_answer", answer: String(Math.round(mindDialValue)) }));
  on("btn-md-change", () => sendAction({ type: "md_set_dial", value: Math.round(mindDialValue), unlock: true }));
  on("btn-md-secret", () => {
    mindDialShowSecret = !mindDialShowSecret;
    render();
  });
  on("btn-md-aloud", () => sendAction({ type: "md_give_clue", clue: "" }));
  on("btn-md-new-card", () => sendAction({ type: "skip_prompt" }));
  document.getElementById("md-clue-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const clue = document.getElementById("md-clue-input").value.trim();
    if (!clue) return showToast("Type a clue first, or say it out loud.", true);
    sendAction({ type: "md_give_clue", clue });
  });
}

function bindMindDialSide(room) {
  const on = (id, action) => document.getElementById(id)?.addEventListener("click", () => sendAction(action));
  on("btn-md-skip", { type: "skip_prompt" });
  on("btn-md-pass", { type: "md_pass_clue" });
  on("btn-md-reveal", { type: "reveal_now" });
  on("btn-md-next", { type: room.phase === "reveal" ? "lock_scores" : "next_round" });
}
