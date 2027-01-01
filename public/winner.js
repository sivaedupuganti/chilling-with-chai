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

  if (room.template === "keep-one") {
    const rounds = Number(room.round || 1);
    const topScore = room.winners?.[0]?.score || 0;
    if (!topScore) winnerHeading = "Nobody scored!";
    funStat = `Kept the lowest unique number in ${topScore} of ${rounds} ${rounds === 1 ? "round" : "rounds"}`;
  }

  if (room.template === "codenames") {
    winnerHeading = `${room.codenames?.winner === "blue" ? "Blue" : "Red"} Team Wins!`;
    funStat = codenamesWinnerLine(room);
  }

  if (!podium.length && room.template !== "codenames") {
    podium = players.slice(0, 3).map((p) => ({
      name: p.name || "Player",
      score: Number(p.score) || 0,
      color: p.color || "#818cf8",
    }));
  }

  const roundStatLine = room.template === "codenames"
    ? `${players.length} ${players.length === 1 ? "player" : "players"}`
    : isLightning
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
  return `<a id="btn-send-family" class="btn btn-whatsapp btn-lg" href="${esc(href)}" target="_blank" rel="noopener noreferrer">Share on WhatsApp</a>`;
}

// The room plays on, so what comes next stays in this room.
function renderPlayOn(room, { playAgain, extra = "" } = {}) {
  if (room.isHost) {
    const next = room.nextGame;
    return `
      <div class="host-controls play-next">
        ${playAgain || `<button id="btn-play-again" class="btn btn-gold btn-lg">Play Again</button>`}
        ${next ? `<button type="button" class="btn btn-teal btn-lg" data-next-game="${esc(next.id)}">Next: ${esc(next.icon)} ${esc(next.title)}</button>` : ""}
        <button type="button" id="btn-switch-game" class="btn btn-ghost btn-sm" data-open-switch-game="true">All games</button>
        ${extra}
      </div>`;
  }
  if (room.isPreview || !getMe()) return "";
  return `<p class="play-on-note">Stay right here. The next game starts in this room.</p>`;
}

// A quiet way to take the fun elsewhere. It must not pull players away from this room.
function renderOwnGameInvite(room) {
  // The host has Play Again, and a shared TV screen is nobody's phone.
  if (room.isHost || room.isPreview || !getMe()) return "";
  return `
    <p class="own-game-note">
      Liked it? Another time, with other friends:
      <button id="btn-own-game" type="button" class="link-button">start your own room</button>
      (this leaves the current one).
    </p>`;
}

// Keep feedback and WhatsApp visible. The other share options stay folded.
function renderShare(room) {
  const info = getWinnerCardSummary(room);
  const open = state.moreShare === moreShareKey(room) ? "open" : "";
  const canGiveFeedback = !room.isPreview && (room.isHost || getMe());
  return `
    <div class="after-share">
      <div class="winner-share-actions">
        ${renderSendToFamily(room)}
        ${canGiveFeedback ? `<button id="btn-post-game-feedback" type="button" class="btn btn-ghost">Help improve</button>` : ""}
      </div>
      <details id="more-share" class="more-share" ${open}>
        <summary>More ways to share</summary>
        <div class="winner-share-card">
          <canvas id="winner-card-canvas" class="winner-card-canvas" width="1080" height="1350" aria-label="Shareable winner card for ${esc(info.gameTitle)}"></canvas>
          <div class="winner-share-actions">
            <button id="btn-share-result" type="button" class="btn btn-gold">📤 Share Picture</button>
            <button id="btn-copy-recap" type="button" class="btn btn-teal btn-sm">📋 Copy Recap</button>
            <button id="btn-download-card" type="button" class="btn btn-ghost btn-sm">⬇️ Save Card</button>
          </div>
          <details class="winner-recap">
            <summary>See the message</summary>
            <pre id="winner-recap-preview" class="winner-recap-preview">${esc(buildWinnerRecapText(room))}</pre>
          </details>
          ${renderOwnGameInvite(room)}
        </div>
      </details>
    </div>`;
}

function moreShareKey(room) {
  return `${room.code}:${room.gameId}:${room.round}`;
}

// What's next, then sharing: the same order under every game's winner.
function renderAfterGame(room, options) {
  return `<div class="after-game">${renderPlayOn(room, options)}${renderShare(room)}</div>`;
}

async function startOwnGame(room) {
  // Not through sendAction: it would show the new room first, and then leave that one.
  const ctx = typeof getClientContext === "function" ? getClientContext() : {};
  const { ok, data: created } = await apiFetch("/api/action", {
    method: "POST",
    body: JSON.stringify({ type: "create_room", gameId: room.gameId, clientId: state.clientId, attribution: getAttribution(), ...ctx }),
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
  document.getElementById("btn-post-game-feedback")?.addEventListener("click", () => window.ChaiFeedback?.openDrawer());
  bindShareChoices(room);
  document.getElementById("btn-own-game")?.addEventListener("click", async (event) => {
    const btn = event.currentTarget;
    btn.disabled = true;
    window.soundFX.init();
    if (!(await startOwnGame(room))) btn.disabled = false;
  });
}

function bindShareChoices(finishedRoom) {
  // A room update redraws the page, so remember what the player had opened.
  document.getElementById("all-scores")?.addEventListener("toggle", (event) => {
    state.allScores = event.currentTarget.open ? moreShareKey(finishedRoom) : "";
  });
  document.getElementById("more-share")?.addEventListener("toggle", (event) => {
    state.moreShare = event.currentTarget.open ? moreShareKey(finishedRoom) : "";
  });
  const canvas = document.getElementById("winner-card-canvas");
  if (canvas && finishedRoom) {
    drawWinnerCardCanvas(canvas, finishedRoom);
  }

  const copyRecapText = async () => {
    const recap = buildWinnerRecapText(finishedRoom);
    let copied = false;
    try {
      await navigator.clipboard.writeText(recap);
      copied = true;
    } catch {
      try {
        const ta = document.createElement("textarea");
        ta.value = recap;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        copied = document.execCommand("copy");
        document.body.removeChild(ta);
      } catch {}
    }
    return copied;
  };

  const downloadCardPng = async () => {
    if (!canvas) return false;
    const safeSlug = String(finishedRoom?.gameId || "game").replace(/[^a-z0-9-]+/gi, "-");
    const filename = `chilling-with-chai-${safeSlug}-winner.png`;
    const blob = await exportWinnerCardBlob(canvas);
    const link = document.createElement("a");
    if (blob) {
      const objUrl = URL.createObjectURL(blob);
      link.href = objUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(objUrl), 2500);
      return true;
    }
    try {
      link.href = canvas.toDataURL("image/png");
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      return true;
    } catch {
      return false;
    }
  };

  document.getElementById("btn-share-result")?.addEventListener("click", async () => {
    trackShareEvent("winner_card_share", "post_game", finishedRoom);
    const recap = buildWinnerRecapText(finishedRoom);
    const title = `${finishedRoom?.gameTitle || "Chilling with Chai"} — Winner!`;
    if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
      try {
        const blob = await exportWinnerCardBlob(canvas);
        if (blob && typeof File === "function") {
          const file = new File([blob], "chilling-with-chai-winner.png", { type: "image/png" });
          if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
            await navigator.share({ title, text: recap, files: [file] });
            return;
          }
        }
        await navigator.share({ title, text: recap });
        return;
      } catch (err) {
        if (err && err.name === "AbortError") return;
      }
    }
    const saved = await downloadCardPng();
    const copied = await copyRecapText();
    if (saved && copied) {
      showToast("Winner card saved & recap copied — ready to share!");
    } else if (copied) {
      showToast("Winner recap copied — ready to share!");
    } else if (saved) {
      showToast("Winner card PNG downloaded!");
    }
  });

  document.getElementById("btn-copy-recap")?.addEventListener("click", async () => {
    trackShareEvent("winner_recap_copy", "post_game", finishedRoom);
    const copied = await copyRecapText();
    const btn = document.getElementById("btn-copy-recap");
    if (copied && btn) {
      const orig = "📋 Copy Recap";
      btn.textContent = "✓ Recap Copied!";
      setTimeout(() => {
        const cur = document.getElementById("btn-copy-recap");
        if (cur) cur.textContent = orig;
      }, 2200);
    }
    showToast(copied ? "Winner recap copied — paste into WhatsApp or SMS!" : "Could not copy recap.");
  });

  document.getElementById("btn-download-card")?.addEventListener("click", async () => {
    trackShareEvent("winner_card_download", "post_game", finishedRoom);
    const saved = await downloadCardPng();
    showToast(saved ? "Winner card PNG saved!" : "Could not export winner card.");
  });
}

// Equal scores share a place, so 10, 10 and 7 are gold, gold and bronze. All zero means no medals.
function podiumPlace(podium, idx) {
  return podium.filter((entry) => entry.score > podium[idx].score).length;
}

function podiumMedal(podium, idx) {
  return podium.some((entry) => entry.score !== 0) ? ["🥇", "🥈", "🥉"][podiumPlace(podium, idx)] : "";
}

function buildWinnerRecapText(room) {
  const info = getWinnerCardSummary(room);
  const maxScore = Math.max(1, info.podium[0]?.score || 1);
  const barColors = ["🟨", "🟧", "🟪"];
  const podiumLines = info.podium.map((entry, idx) => {
    const blocks = Math.max(1, Math.min(5, Math.round((entry.score / maxScore) * 5)));
    const bar = barColors[podiumPlace(info.podium, idx)].repeat(blocks) + "⬛".repeat(5 - blocks);
    const scoreText = info.isStarshot
      ? `${entry.score} pts (${(entry.score * 10).toLocaleString()} km)`
      : `${entry.score} pts`;
    return `${podiumMedal(info.podium, idx)} ${entry.name} ${bar} ${scoreText}`.trim();
  });
  const challenge = `That was fun! Try it with your friends, free and no app: ${buildRecapUrl(room)}`;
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

// A tall card, because it is mostly looked at on phones.
const WINNER_CARD_W = 1080;
const WINNER_CARD_H = 1350;

function drawWinnerCardCanvas(canvas, room) {
  if (!canvas || typeof canvas.getContext !== "function") return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const W = WINNER_CARD_W;
  const H = WINNER_CARD_H;
  canvas.width = W;
  canvas.height = H;

  const info = getWinnerCardSummary(room);
  const display = '"Plus Jakarta Sans", "Inter", system-ui, sans-serif';
  const emoji = '"Apple Color Emoji", "Segoe UI Emoji", sans-serif';
  const text = (value, x, y, font, color, maxWidth = W - 160) => {
    ctx.font = font;
    ctx.fillStyle = color;
    ctx.fillText(fitCanvasText(ctx, value, maxWidth), x, y);
  };
  const glow = (x, y, radius, color) => {
    const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
    g.addColorStop(0, color);
    g.addColorStop(1, "rgba(15, 10, 40, 0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);
  };

  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, "#1b1145");
  bg.addColorStop(1, "#0b1020");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);
  glow(W / 2, 330, 620, "rgba(251, 191, 36, 0.30)");
  glow(0, H, 700, "rgba(236, 72, 153, 0.20)");
  glow(W, H * 0.6, 600, "rgba(56, 189, 248, 0.18)");

  // Confetti around the edges, the same on every drawing.
  const colors = ["#fbbf24", "#34d399", "#818cf8", "#fb7185", "#38bdf8"];
  for (let i = 0; i < 70; i += 1) {
    const x = (i % 2 ? 40 : W - 220) + ((i * 97) % 180);
    const y = 140 + ((i * 263) % 720);
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate((i * 41 * Math.PI) / 180);
    ctx.globalAlpha = 0.35 + (i % 4) * 0.12;
    ctx.fillStyle = colors[i % colors.length];
    ctx.fillRect(-9, -4, 18, 8);
    ctx.restore();
  }
  ctx.globalAlpha = 1;

  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  text("☕  CHILLING WITH CHAI", W / 2, 86, `800 30px ${display}`, "#fde68a");
  text(info.gameTitle.toUpperCase(), W / 2, 136, `700 26px ${display}`, "#c7d2fe");

  text("👑", W / 2, 300, `190px ${emoji}`, "#ffffff");

  // The winner's name, as large as it fits.
  const heading = info.winnerHeading;
  let size = 108;
  ctx.font = `800 ${size}px ${display}`;
  while (size > 60 && ctx.measureText(heading).width > W - 120) {
    size -= 4;
    ctx.font = `800 ${size}px ${display}`;
  }
  const gold = ctx.createLinearGradient(0, 430, 0, 540);
  gold.addColorStop(0, "#fef3c7");
  gold.addColorStop(1, "#fbbf24");
  text(heading, W / 2, 490, `800 ${size}px ${display}`, gold, W - 120);
  text(info.roundStatLine, W / 2, 590, `600 32px ${display}`, "#e2e8f0");

  info.podium.slice(0, 3).forEach((entry, idx) => {
    const y = 670 + idx * 158;
    const medal = podiumMedal(info.podium, idx);
    const first = medal === "🥇";
    drawRoundedRectPath(ctx, 80, y, W - 160, 134, 34);
    ctx.fillStyle = first ? "rgba(251, 191, 36, 0.20)" : "rgba(255, 255, 255, 0.08)";
    ctx.fill();
    ctx.strokeStyle = first ? "rgba(251, 191, 36, 0.80)" : "rgba(255, 255, 255, 0.16)";
    ctx.lineWidth = first ? 3 : 2;
    ctx.stroke();

    ctx.textAlign = "left";
    text(medal, 116, y + 70, `64px ${emoji}`, "#ffffff");
    text(entry.name, 224, y + 69, `700 46px ${display}`, "#ffffff", 500);
    ctx.textAlign = "right";
    const score = `${entry.score} pts`;
    const color = first ? "#fbbf24" : "#e2e8f0";
    if (info.isStarshot) {
      text(score, W - 120, y + 50, `800 42px ${display}`, color, 240);
      text(`${(entry.score * 10).toLocaleString()} km`, W - 120, y + 96, `600 26px ${display}`, "#cbd5e1", 240);
    } else {
      text(score, W - 120, y + 69, `800 46px ${display}`, color, 240);
    }
  });

  ctx.textAlign = "center";
  drawRoundedRectPath(ctx, 80, 1170, W - 160, 112, 56);
  const pill = ctx.createLinearGradient(80, 0, W - 80, 0);
  pill.addColorStop(0, "#f59e0b");
  pill.addColorStop(1, "#fbbf24");
  ctx.fillStyle = pill;
  ctx.fill();
  text("Play it with your friends", W / 2, 1210, `800 36px ${display}`, "#1c1204", W - 240);
  text(`Free, no app • chillinwithchai.fun${room.gamePage || ""}`, W / 2, 1254, `600 26px ${display}`, "#3b2503", W - 220);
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

function renderTopScores(room, info) {
  const rows = info.podium
    .map((entry, idx) => `<li><span>${podiumMedal(info.podium, idx)} ${esc(entry.name)}</span><strong>${esc(String(entry.score))} pts</strong></li>`)
    .join("");
  return `<ol class="top-scores">${rows}</ol>`;
}

function renderFinished(room) {
  const info = getWinnerCardSummary(room);
  const voteResults = room.template === "prompt-vote" ? renderVoteResults(room) : null;
  const winnerHeading = voteResults && room.winners?.length >= 4
    ? `${room.winners.length} players tie!`
    : info.winnerHeading;
  return `
    <section class="stage-stack finished-stack">
      <div class="victory-card">
        <span class="victory-game">${esc(info.gameTitle)}</span>
        <div class="crown">👑</div>
        <h1 class="winner-title">${esc(winnerHeading)}</h1>
        <p class="victory-stat">${esc(info.funStat)}</p>
      </div>
      ${voteResults?.winners || ""}
      ${voteResults ? renderPlayOn(room) : renderTopScores(room, info)}
      ${voteResults ? renderTopScores(room, info) : renderAfterGame(room)}
      ${voteResults?.others || ""}
      ${voteResults ? renderShare(room) : ""}
      ${room.template === "most-likely" ? renderMostLikelyTitles(room) : ""}
      <details id="all-scores" class="all-scores" ${state.allScores === moreShareKey(room) ? "open" : ""}>
        <summary>All scores</summary>
        ${renderLeaderboard(room)}
      </details>
    </section>
  `;
}
