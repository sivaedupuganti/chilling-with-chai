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
let hostAudioEl = null;
let hostAudioStopTimer = null;
let hostAudioLastPromptKey = "";

function stopHostAudio() {
  if (hostAudioStopTimer) {
    clearTimeout(hostAudioStopTimer);
    hostAudioStopTimer = null;
  }
  if (hostAudioEl) {
    try {
      hostAudioEl.pause();
      hostAudioEl.currentTime = 0;
    } catch {}
  }
}

function playHostAudio(url, clipSeconds = 15, onStateChange = null) {
  if (!url) return;
  stopHostAudio();
  if (!hostAudioEl) {
    hostAudioEl = new Audio();
    hostAudioEl.preload = "auto";
  }
  if (hostAudioEl.src !== url) {
    hostAudioEl.src = url;
  }
  hostAudioEl.currentTime = 0;
  const durMs = Math.max(5, Math.min(30, Number(clipSeconds || 15))) * 1000;
  const p = hostAudioEl.play();
  if (p && typeof p.then === "function") {
    p.then(() => {
      if (onStateChange) onStateChange("playing");
      hostAudioStopTimer = setTimeout(() => {
        stopHostAudio();
        if (onStateChange) onStateChange("ended");
      }, durMs);
    }).catch(() => {
      if (onStateChange) onStateChange("blocked");
    });
  }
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
  const secs = Number(pr.clipSeconds || 15);
  return `
    <div class="tint-card tint-indigo" style="margin:0 auto 10px;padding:12px 16px;border-radius:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;max-width:560px;width:100%;">
      <div style="display:flex;flex-direction:column;gap:2px;">
        <strong style="font-size:0.9rem;">🎵 ${isReveal && pr.songTitle ? `${esc(pr.songTitle)}${pr.artistName ? ` — ${esc(pr.artistName)}` : ""}` : "Host Screen Audio"}</strong>
        <span id="host-audio-status" style="font-size:0.76rem;color:var(--tint-ink);">${secs}s song preview • plays on Host screen only</span>
      </div>
      <div style="display:flex;gap:6px;">
        <button type="button" id="btn-host-audio-play" class="btn btn-gold btn-sm">▶ ${isReveal ? "Replay Song" : "Play Tune"}</button>
        <button type="button" id="btn-host-audio-stop" class="btn btn-ghost btn-sm">⏹ Stop</button>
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
