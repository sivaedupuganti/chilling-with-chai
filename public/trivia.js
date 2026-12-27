// Trivia, Flag Quest and Melody Maestro: teams, flags and song previews.

// Colors come from the tint-* classes in styles.css, so they follow light and dark mode.
const TEAM_META = {
  red: { label: "Red", icon: "🔴", tint: "tint-red" },
  blue: { label: "Blue", icon: "🔵", tint: "tint-blue" },
  green: { label: "Green", icon: "🟢", tint: "tint-green" },
  amber: { label: "Gold", icon: "🟡", tint: "tint-amber" },
};

function getTriviaTeamIds(room) {
  if (room?.teamScores) return Object.keys(room.teamScores).filter((t) => TEAM_META[t]);
  const count = Math.max(2, Math.min(4, Number(room?.settings?.teamCount || 2)));
  return ["red", "blue", "green", "amber"].slice(0, count);
}

function renderTeamBadge(team) {
  const m = TEAM_META[team];
  if (!m) return "";
  return `<span class="${m.tint}" style="display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;font-size:0.68rem;font-weight:800;letter-spacing:0.04em;margin-left:5px;background:var(--tint-pill);color:var(--tint-ink);">${m.label.toUpperCase()}</span>`;
}

function renderTeamScoreBanner(room) {
  if (!room.teamScores) return "";
  const teamIds = getTriviaTeamIds(room);
  return `
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;width:100%;max-width:720px;margin:0 auto 12px;">
      ${teamIds
        .map((t) => {
          const m = TEAM_META[t];
          const score = Number(room.teamScores[t] || 0);
          const active = room.activeTurnTeam === t;
          return `
            <div class="${m.tint}" style="background:var(--tint-bg);border:${active ? "2.5px" : "1.5px"} solid ${active ? "var(--tint-ink)" : "var(--tint-border)"};border-radius:14px;padding:10px 14px;display:flex;justify-content:space-between;align-items:center;">
              <span style="font-weight:800;color:var(--tint-ink);font-size:0.84rem;">${m.icon} ${m.label.toUpperCase()}${active ? " ⚡" : ""}</span>
              <strong style="font-size:1.3rem;color:var(--tint-strong);">${score}</strong>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

function bindTeamLobbyEvents() {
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
}

function renderTriviaModifierPills(room) {
  if (room.template !== "trivia") return "";
  const s = room.settings || {};
  const pills = [];
  if (s.teamMode) {
    const tc = Math.max(2, Math.min(4, Number(s.teamCount || 2)));
    pills.push(`<span class="pill tint-pill tint-blue">${tc} Teams</span>`);
  } else if (s.allowModeSwitch) {
    pills.push(`<span class="pill tint-pill tint-green">🏃 Solo Sprint</span>`);
  }
  if (s.lightningMode) {
    const rpt = Math.max(1, Math.min(5, Number(s.roundsPerTeam || 2)));
    pills.push(`<span class="pill tint-pill tint-amber">⚡ Team Blitz (${s.timerSeconds || 30}s × ${rpt} ${rpt === 1 ? "round" : "rounds"}/team)</span>`);
  }
  if (s.scribeMode) pills.push(`<span class="pill tint-pill tint-violet">📝 1 Scribe per Team</span>`);
  if (s.alternatingTurns && !s.lightningMode) pills.push(`<span class="pill tint-pill tint-green">⇄ Alternating Turns</span>`);
  if (s.speedBonus && !s.lightningMode) pills.push(`<span class="pill tint-pill tint-amber">⚡ +1 Speed Bonus</span>`);
  if (s.streakBonus) pills.push(`<span class="pill tint-pill tint-red">🔥 +1 Streak Bonus (3+)</span>`);
  if (s.audioMode) pills.push(`<span class="pill tint-pill tint-indigo">🎵 Song Clips (Host screen)</span>`);
  if (!pills.length) return "";
  return `<div style="display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 4px;">${pills.join("")}</div>`;
}

// --- Host-screen-only Song Preview Audio Controller ---
// Every room update redraws the card, so what the clip is doing lives here and paintHostAudioCard() shows it.
let hostAudioEl = null;
let hostAudioUnlocked = false;
let hostAudioLastPromptKey = "";
let hostAudioStatus = "idle"; // idle, loading, playing, stopped, ended, blocked or failed
let hostAudioClipSeconds = 15;
let hostAudioRun = 0; // Goes up with every play and stop, so a late answer from an older play() is ignored.

// 0.1 seconds of silence (8 kHz, 8 bit, mono).
const SILENT_CLIP = `data:audio/wav;base64,UklGRkYDAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YSIDAACA${"gICA".repeat(267)}`;

function getHostAudioEl() {
  if (!hostAudioEl) {
    hostAudioEl = new Audio();
    hostAudioEl.preload = "auto";
    hostAudioEl.addEventListener("timeupdate", () => {
      if (hostAudioStatus !== "playing") return;
      if (hostAudioEl.currentTime >= hostAudioClipSeconds) stopHostAudio("ended");
      else paintHostAudioCard();
    });
    hostAudioEl.addEventListener("ended", () => {
      if (hostAudioStatus === "playing") stopHostAudio("ended");
    });
  }
  return hostAudioEl;
}

// Browsers only allow sound that follows a tap. The clip arrives a moment after the host taps
// Start or Next, so play silence during the tap: the same player may then start the clip itself.
function primeHostAudio(room) {
  if (hostAudioUnlocked || !room?.isHost || !room.settings?.audioMode) return;
  const el = getHostAudioEl();
  el.src = SILENT_CLIP;
  el.play()?.then(() => { hostAudioUnlocked = true; }).catch(() => {});
}

function stopHostAudio(status = "idle") {
  hostAudioRun += 1;
  hostAudioStatus = status;
  if (hostAudioEl) {
    try {
      hostAudioEl.pause();
      hostAudioEl.currentTime = 0;
    } catch {}
  }
  paintHostAudioCard();
}

function playHostAudio(url, clipSeconds = 15) {
  if (!url) return;
  stopHostAudio("loading");
  const run = hostAudioRun;
  const el = getHostAudioEl();
  if (el.src !== url) el.src = url;
  hostAudioClipSeconds = Math.max(5, Math.min(30, Number(clipSeconds || 15)));
  const settle = (status) => {
    if (run !== hostAudioRun) return;
    hostAudioStatus = status;
    paintHostAudioCard();
  };
  Promise.resolve(el.play()).then(
    () => settle("playing"),
    (err) => settle(err?.name === "NotAllowedError" ? "blocked" : "failed")
  );
}

function paintHostAudioCard() {
  const card = document.getElementById("host-audio-card");
  if (!card) return;
  const playing = hostAudioStatus === "playing";
  const blocked = hostAudioStatus === "blocked";
  const button = card.dataset.playLabel;
  const played = playing ? Math.min(hostAudioEl.currentTime, hostAudioClipSeconds) : 0;
  card.classList.toggle("needs-tap", blocked);
  card.classList.toggle("tint-amber", blocked);
  card.classList.toggle("tint-indigo", !blocked);
  document.getElementById("host-audio-status").textContent = {
    idle: "Plays on the Host screen only",
    loading: "Loading the clip…",
    playing: "🔊 Playing on the Host screen…",
    stopped: `Stopped. Tap ${button} to hear it again`,
    ended: `Clip finished. Tap ${button} to hear it again`,
    blocked: `🔇 Your browser blocked the sound. Tap ${button} so everyone can hear it!`,
    failed: `The clip did not load. Tap ${button} to try again`,
  }[hostAudioStatus];
  document.getElementById("host-audio-fill").style.width = `${(played / hostAudioClipSeconds) * 100}%`;
  document.getElementById("host-audio-left").textContent = playing
    ? `${Math.ceil(hostAudioClipSeconds - played)}s left`
    : `${card.dataset.clipSeconds}s clip`;
}

function renderHostAudioCard(room, isReveal = false) {
  const pr = room?.currentPrompt;
  if (!pr || !pr.hasAudio) return "";
  if (!room.isHost) {
    if (isReveal) {
      return pr.songTitle
        ? `<div class="tint-card tint-indigo" style="margin:6px auto 10px;padding:8px 14px;border-radius:12px;font-size:0.86rem;font-weight:700;display:inline-flex;align-items:center;gap:6px;">🎵 ${esc(pr.songTitle)}${pr.artistName ? ` — ${esc(pr.artistName)}` : ""}</div>`
        : "";
    }
    return `
      <div class="tint-card tint-indigo" style="margin:0 auto 10px;padding:10px 16px;border-radius:14px;font-size:0.9rem;font-weight:700;text-align:center;max-width:520px;">
        🔊 Listen to the tune playing on the Host screen and pick the movie!
      </div>
    `;
  }
  const label = isReveal ? "▶\u00a0Replay\u00a0Song" : "▶\u00a0Play\u00a0Tune";
  const title = isReveal && pr.songTitle ? `${pr.songTitle}${pr.artistName ? ` — ${pr.artistName}` : ""}` : "Host Screen Audio";
  return `
    <div id="host-audio-card" class="tint-card tint-indigo host-audio-card" data-play-label="${label}" data-clip-seconds="${Number(pr.clipSeconds || 15)}">
      <div class="host-audio-text">
        <strong>🎵 ${esc(title)}</strong>
        <span id="host-audio-status" role="status"></span>
      </div>
      <div class="host-audio-buttons">
        <button type="button" id="btn-host-audio-play" class="btn btn-gold btn-sm">${label}</button>
        <button type="button" id="btn-host-audio-stop" class="btn btn-ghost btn-sm">⏹ Stop</button>
      </div>
      <div class="host-audio-progress" aria-hidden="true">
        <div class="host-audio-bar"><div id="host-audio-fill" class="host-audio-fill"></div></div>
        <span id="host-audio-left" class="host-audio-left"></span>
      </div>
    </div>
  `;
}

function renderFlagHtml(prompt, compact = false) {
  const flagCode = prompt?.flagCode || "";
  const flagEmoji = prompt?.flagEmoji || "";
  if (!flagCode && !flagEmoji) return "";
  const cls = compact ? "flag-display flag-display-sm" : "flag-display";
  if (flagCode) {
    return `<div class="${cls}"><img src="https://flagcdn.com/w640/${esc(flagCode)}.png" alt="Flag" loading="eager" onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='inline-block';" /><span class="flag-emoji-fallback" style="display:none;">${esc(flagEmoji)}</span></div>`;
  }
  return `<div class="${cls}"><span class="flag-emoji-fallback">${esc(flagEmoji)}</span></div>`;
}
