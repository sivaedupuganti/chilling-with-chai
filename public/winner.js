// Final screen and the winner card players can share.

function getWinnerCardSummary(room) {
  const isLightning = room.template === "trivia" && Boolean(room.settings?.lightningMode);
  const isDialTeams = room.template === "mind-dial" && Boolean(room.settings?.teamMode);
  const isStarshot = room.template === "starshot";
  const players = Array.isArray(room.players) ? [...room.players] : [];
  players.sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0));

  let winnerHeading = "Game Complete!";
  let funStat = "";
  let podium = [];

  if (isLightning || isDialTeams) {
    const rpt = Math.max(1, Math.min(5, Number(room.settings?.roundsPerTeam || 2)));
    const winningTeamIds =
      room.winningTeams && room.winningTeams.length
        ? room.winningTeams
        : Array.from(new Set((room.winners || []).map((w) => w.team).filter(Boolean)));
    const teamLabels = winningTeamIds.map((t) => {
      const m = TEAM_META[t];
      return m ? `${m.icon} ${m.label} Team` : `${t} Team`;
    });
    const topScore = room.winners?.[0]?.score ?? 0;
    winnerHeading =
      teamLabels.length > 1
        ? `${teamLabels.join(" & ")} Tie!`
        : teamLabels.length === 1
        ? `${teamLabels[0]} Wins!`
        : "Game Complete!";
    const memberNames = (room.winners || []).map((w) => w.name).join(", ");
    const roundsText = isDialTeams ? `${room.round} rounds` : `${rpt} ${rpt === 1 ? "round" : "rounds"} per team`;
    funStat = `Most points (${topScore} pts) after ${roundsText}${memberNames ? ` • ${memberNames}` : ""}`;

    if (room.teamScores && typeof room.teamScores === "object") {
      podium = Object.entries(room.teamScores)
        .map(([teamKey, score]) => {
          const m = TEAM_META[teamKey];
          return {
            name: m ? `${m.label} Team` : `${teamKey} Team`,
            score: Number(score) || 0,
            color: m?.color || "#f59e0b",
          };
        })
        .sort((a, b) => b.score - a.score)
        .slice(0, 3);
    }
  } else {
    const winners = Array.isArray(room.winners) && room.winners.length ? room.winners : players.slice(0, 1);
    const names = winners.map((w) => w.name).filter(Boolean).join(" & ") || "Champion";
    winnerHeading = `${names} ${winners.length > 1 ? "Win!" : "Wins!"}`;
    const topScore = winners[0]?.score ?? room.settings?.targetScore ?? 0;
    const rounds = Number(room.round || 1);
    funStat = `Reached ${topScore} points${
      isStarshot ? ` (${(topScore * 10).toLocaleString()} km altitude)` : ""
    } in ${rounds} ${rounds === 1 ? "round" : "rounds"}!`;
  }

  if (room.template === "most-likely") {
    const rounds = Number(room.round || 1);
    const topScore = room.winners?.[0]?.score || 0;
    if (!topScore) winnerHeading = "Everyone's a Winner!";
    funStat = topScore
      ? `Picked the room's favorite in ${topScore} of ${rounds} ${rounds === 1 ? "round" : "rounds"}`
      : "Nobody scored this time, but there are titles for all";
  }

  if (!podium.length) {
    podium = players.slice(0, 3).map((p) => ({
      name: p.name || "Player",
      score: Number(p.score) || 0,
      color: p.color || "#818cf8",
    }));
  }

  const roundStatLine = isLightning
    ? `⚡ Team Blitz • ${players.length} ${players.length === 1 ? "player" : "players"}`
    : isStarshot
    ? `🚀 ${Number(room.round || 1)} ${Number(room.round || 1) === 1 ? "round" : "rounds"} • ${players.length} ${players.length === 1 ? "player" : "players"} • ${((podium[0]?.score || 0) * 10).toLocaleString()} km`
    : `🏆 ${Number(room.round || 1)} ${Number(room.round || 1) === 1 ? "round" : "rounds"} • ${players.length} ${players.length === 1 ? "player" : "players"}`;

  return {
    gameTitle: room.gameTitle || "Chilling with Chai",
    winnerHeading,
    funStat,
    roundStatLine,
    podium,
    isStarshot,
  };
}

// Opens the page of the game that was just played.
function buildRecapUrl(room) {
  const baseUrl = (state.serverInfo && state.serverInfo.baseUrl) || "https://chillinwithchai.fun";
  return `${baseUrl}${room.gamePage || "/"}?utm_source=recap`;
}

function codenamesWinnerLine(room) {
  const team = room.codenames?.winner === "blue" ? "blue" : "red";
  const names = room.players.filter((p) => p.team === team).map((p) => p.name);
  return `${team === "blue" ? "🔵 Blue" : "🔴 Red"} Team wins${names.length ? `: ${names.join(", ")}` : "!"}`;
}

function renderSendToFamily(room) {
  const href = `https://wa.me/?text=${encodeURIComponent(buildWinnerRecapText(room))}`;
  return `<a id="btn-send-family" class="btn btn-whatsapp btn-lg" href="${esc(href)}" target="_blank" rel="noopener noreferrer">💬 Send to family group</a>`;
}

function renderOwnGameInvite(room) {
  // The host has Play Again, and a shared TV screen is nobody's phone.
  if (room.isHost || room.isPreview || !getMe()) return "";
  return `
    <div class="own-game-card">
      <strong>Had fun? Now it's your turn to host.</strong>
      <button id="btn-own-game" type="button" class="btn btn-gold btn-lg">Start a game with your own group</button>
      <span>Opens a new ${esc(room.gameTitle)} room and leaves this one.</span>
    </div>`;
}

// For the games that have their own final screen.
function renderAfterGame(room) {
  return `<div class="after-game">${renderOwnGameInvite(room)}${renderSendToFamily(room)}</div>`;
}

async function startOwnGame(room) {
  // Not through sendAction: it would show the new room first, and then leave that one.
  const { ok, data: created } = await apiFetch("/api/action", {
    method: "POST",
    body: JSON.stringify({ type: "create_room", gameId: room.gameId, clientId: state.clientId, attribution: getAttribution() }),
  }).catch(() => ({ ok: false }));
  if (!ok || !created?.code) {
    showToast(created?.message || "Could not start a new room. Please try again.", true);
    return false;
  }
  await sendAction({ type: "leave_room" });
  disconnectRoom();
  state.roomCode = created.code;
  state.role = "host";
  saveSession({ roomCode: created.code, role: "host", clientId: state.clientId });
  connectSSE();
  return true;
}

function bindAfterGameEvents(room) {
  document.getElementById("btn-send-family")?.addEventListener("click", () => trackShareEvent("whatsapp", "post_game", room));
  document.getElementById("btn-own-game")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    window.soundFX.init();
    if (!(await startOwnGame(room))) btn.disabled = false;
  });
}

function buildWinnerRecapText(room) {
  const info = getWinnerCardSummary(room);
  const medals = ["🥇", "🥈", "🥉"];
  const maxScore = Math.max(1, info.podium[0]?.score || 1);
  const barColors = ["🟨", "🟧", "🟪"];
  const podiumLines = info.podium.map((entry, idx) => {
    const blocks = Math.max(1, Math.min(5, Math.round((entry.score / maxScore) * 5)));
    const bar = barColors[idx].repeat(blocks) + "⬛".repeat(5 - blocks);
    const scoreText = info.isStarshot
      ? `${entry.score} pts (${(entry.score * 10).toLocaleString()} km)`
      : `${entry.score} pts`;
    return `${medals[idx]} ${entry.name} ${bar} ${scoreText}`;
  });
  const challenge = `Can your family beat us? Play free, no app needed: ${buildRecapUrl(room)}`;
  if (room.template === "codenames") {
    return [`☕ Chilling with Chai — ${info.gameTitle}`, `👑 ${codenamesWinnerLine(room)}`, challenge].join("\n");
  }
  return [
    `☕ Chilling with Chai — ${info.gameTitle}`,
    `👑 ${info.winnerHeading}`,
    info.roundStatLine,
    ...podiumLines,
    challenge,
  ].join("\n");
}

function drawRoundedRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

function fitCanvasText(ctx, text, maxWidth) {
  const raw = String(text || "");
  if (ctx.measureText(raw).width <= maxWidth) return raw;
  let out = raw;
  while (out.length > 1 && ctx.measureText(out + "…").width > maxWidth) {
    out = out.slice(0, -1);
  }
  return out + "…";
}

function drawWinnerCardCanvas(canvas, room) {
  if (!canvas || typeof canvas.getContext !== "function") return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const W = 1200;
  const H = 630;
  canvas.width = W;
  canvas.height = H;

  const info = getWinnerCardSummary(room);

  // Rich dark celebration gradient background
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#0f172a");
  bg.addColorStop(0.55, "#1e1b4b");
  bg.addColorStop(1, "#312e81");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Warm golden ambient glow behind crown/podium
  const glow = ctx.createRadialGradient(W / 2, 165, 20, W / 2, 165, 420);
  glow.addColorStop(0, "rgba(245, 158, 11, 0.28)");
  glow.addColorStop(1, "rgba(245, 158, 11, 0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, H);

  // Subtle deterministic confetti accents
  const confettiColors = ["#fbbf24", "#34d399", "#818cf8", "#fb7185", "#38bdf8"];
  const dots = [
    [96, 115, 7], [175, 78, 5], [260, 148, 6], [1040, 108, 7], [1110, 175, 5],
    [955, 84, 6], [128, 495, 6], [1072, 480, 7], [84, 310, 5], [1124, 330, 6],
  ];
  dots.forEach(([x, y, r], i) => {
    ctx.fillStyle = confettiColors[i % confettiColors.length];
    ctx.globalAlpha = 0.55;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.globalAlpha = 1;

  // Outer frame border
  drawRoundedRectPath(ctx, 24, 24, W - 48, H - 48, 28);
  ctx.strokeStyle = "rgba(255, 255, 255, 0.14)";
  ctx.lineWidth = 2;
  ctx.stroke();

  // Top bar: brand pill + game badge
  ctx.textBaseline = "middle";
  ctx.font = '700 22px "Inter", system-ui, -apple-system, sans-serif';
  ctx.fillStyle = "#fde68a";
  ctx.textAlign = "left";
  ctx.fillText("☕ CHILLING WITH CHAI", 64, 72);

  ctx.font = '700 20px "Inter", system-ui, -apple-system, sans-serif';
  const gameLabel = fitCanvasText(ctx, info.gameTitle.toUpperCase(), 420);
  const pillW = Math.min(460, ctx.measureText(gameLabel).width + 44);
  drawRoundedRectPath(ctx, W - 64 - pillW, 50, pillW, 44, 22);
  ctx.fillStyle = "rgba(255, 255, 255, 0.12)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.22)";
  ctx.lineWidth = 1.5;
  ctx.stroke();
  ctx.fillStyle = "#f8fafc";
  ctx.textAlign = "center";
  ctx.fillText(gameLabel, W - 64 - pillW / 2, 72);

  // Crown & Winner Title
  ctx.font = '48px "Apple Color Emoji", "Segoe UI Emoji", sans-serif';
  ctx.textAlign = "center";
  ctx.fillText("👑", W / 2, 138);

  ctx.font = '800 50px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
  ctx.fillStyle = "#ffffff";
  ctx.fillText(fitCanvasText(ctx, info.winnerHeading, W - 160), W / 2, 202);

  ctx.font = '600 23px "Inter", system-ui, sans-serif';
  ctx.fillStyle = "#cbd5e1";
  ctx.fillText(fitCanvasText(ctx, info.roundStatLine, W - 160), W / 2, 248);

  // Top-3 Podium Columns (2nd | 1st | 3rd)
  const podiumSlots = [
    { rankIdx: 1, medal: "🥈", x: 140, w: 280, h: 185, accent: "#cbd5e1", bg: "rgba(255, 255, 255, 0.08)" },
    { rankIdx: 0, medal: "🥇", x: 445, w: 310, h: 225, accent: "#fbbf24", bg: "rgba(245, 158, 11, 0.18)" },
    { rankIdx: 2, medal: "🥉", x: 780, w: 280, h: 165, accent: "#f59e0b", bg: "rgba(255, 255, 255, 0.06)" },
  ];
  const baseY = 534;

  podiumSlots.forEach((slot) => {
    const entry = info.podium[slot.rankIdx];
    if (!entry) return;
    const topY = baseY - slot.h;
    drawRoundedRectPath(ctx, slot.x, topY, slot.w, slot.h, 20);
    ctx.fillStyle = slot.bg;
    ctx.fill();
    ctx.strokeStyle = slot.rankIdx === 0 ? "rgba(251, 191, 36, 0.65)" : "rgba(255, 255, 255, 0.16)";
    ctx.lineWidth = slot.rankIdx === 0 ? 3 : 1.5;
    ctx.stroke();

    const cx = slot.x + slot.w / 2;
    ctx.textAlign = "center";
    ctx.font = '38px "Apple Color Emoji", "Segoe UI Emoji", sans-serif';
    ctx.fillText(slot.medal, cx, topY + 42);

    ctx.font = '700 28px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
    ctx.fillStyle = "#ffffff";
    ctx.fillText(fitCanvasText(ctx, entry.name, slot.w - 32), cx, topY + 96);

    ctx.font = '800 32px "Plus Jakarta Sans", "Inter", system-ui, sans-serif';
    ctx.fillStyle = slot.accent;
    ctx.fillText(`${entry.score} pts`, cx, topY + 142);

    if (info.isStarshot && slot.h >= 180) {
      ctx.font = '600 17px "Inter", system-ui, sans-serif';
      ctx.fillStyle = "#e2e8f0";
      ctx.fillText(`${(entry.score * 10).toLocaleString()} km`, cx, topY + 174);
    }
  });

  // Subtle footer badge
  ctx.font = '600 20px "Inter", system-ui, sans-serif';
  ctx.fillStyle = "rgba(226, 232, 240, 0.82)";
  ctx.textAlign = "center";
  ctx.fillText(fitCanvasText(ctx, `Can your family beat us? Play free • chillinwithchai.fun${room.gamePage || ""}`, W - 160), W / 2, 574);
}

function exportWinnerCardBlob(canvas) {
  return new Promise((resolve) => {
    if (!canvas) return resolve(null);
    if (typeof canvas.toBlob === "function") {
      try {
        canvas.toBlob((blob) => resolve(blob || null), "image/png");
        return;
      } catch {}
    }
    resolve(null);
  });
}

function renderFinished(room) {
  const info = getWinnerCardSummary(room);
  const recapText = buildWinnerRecapText(room);
  return `
    <section class="stage-stack">
      <div class="victory-card">
        <div class="crown">👑</div>
        <h1 class="winner-title">${esc(info.winnerHeading)}</h1>
        <p style="color:var(--text-muted); margin:0;">${esc(info.funStat)}</p>
      </div>
      ${renderOwnGameInvite(room)}
      <div class="winner-share-card">
        <canvas id="winner-card-canvas" class="winner-card-canvas" width="1200" height="630" aria-label="Shareable winner card for ${esc(info.gameTitle)}"></canvas>
        <pre id="winner-recap-preview" class="winner-recap-preview">${esc(recapText)}</pre>
        <div class="winner-share-actions">
          ${renderSendToFamily(room)}
          <button id="btn-share-result" type="button" class="btn btn-gold">📤 Share Result</button>
          <button id="btn-copy-recap" type="button" class="btn btn-teal btn-sm">📋 Copy Recap</button>
          <button id="btn-download-card" type="button" class="btn btn-ghost btn-sm">⬇️ Save Card</button>
        </div>
      </div>
      ${room.template === "most-likely" ? renderMostLikelyTitles(room) : ""}
      ${renderLeaderboard(room)}
      <div class="host-controls">
        <button id="btn-replay-confetti" class="btn btn-ghost">🎉 Celebrate</button>
        ${room.isHost ? `<button type="button" id="btn-switch-game" class="btn btn-teal" data-open-switch-game="true">🔄 Try Another Game</button><button id="btn-play-again" class="btn btn-gold btn-lg">Play Again</button>` : ""}
      </div>
    </section>
  `;
}
