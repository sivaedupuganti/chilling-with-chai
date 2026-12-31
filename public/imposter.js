// Imposter Word.

// --- Imposter Word (Secret Word Social Deduction — Multi-Device + TV) ---
let impCardHidden = false;

function renderImposterLobby(room) {
  const me = getMe();
  const imp = room.imposter || {};
  const packs = imp.packs || [];
  const settings = room.settings || {};
  const selectedPack = settings.imposterPack || "mix";
  const impCount = Number(settings.imposterCount || 1);
  const impHint = settings.imposterHint !== false;
  const timerSec = Number(settings.timerSeconds ?? 120);
  const votingTimerSec = Math.max(30, Number(settings.votingTimerSeconds ?? 45));

  const settingsMarkup = `
    <div class="imp-settings-grid">
      <div class="imp-setting-block">
        <div class="imp-setting-label">Word Pack</div>
        <div class="imp-pack-grid">
          ${packs
            .map(
              (pk) => `
            <button class="imp-pack-chip ${selectedPack === pk.id ? "is-active" : ""}" data-imp-pack="${esc(pk.id)}" ${room.isHost ? "" : "disabled"}>
              <span>${esc(pk.icon)} ${esc(pk.name)}</span>
              <span class="imp-pack-count">${pk.count}</span>
            </button>`
            )
            .join("")}
        </div>
      </div>

      <div class="imp-setting-row-2">
        <div class="imp-setting-block">
          <div class="imp-setting-label">Imposters</div>
          <div class="imp-seg-row">
            <button class="imp-seg-btn ${impCount === 1 ? "is-active" : ""}" data-imp-count="1" ${room.isHost ? "" : "disabled"}>1 Imposter</button>
            <button class="imp-seg-btn ${impCount === 2 ? "is-active" : ""}" data-imp-count="2" ${room.isHost ? "" : "disabled"}>2 Imposters (4+)</button>
          </div>
        </div>

        <div class="imp-setting-block">
          <div class="imp-setting-label">Category Hint for Imposter</div>
          <div class="imp-seg-row">
            <button class="imp-seg-btn ${impHint ? "is-active" : ""}" data-imp-hint="true" ${room.isHost ? "" : "disabled"}>💡 Hint On</button>
            <button class="imp-seg-btn ${!impHint ? "is-active" : ""}" data-imp-hint="false" ${room.isHost ? "" : "disabled"}>🙈 No Hint</button>
          </div>
        </div>
      </div>

      <div class="imp-setting-row-2">
        <div class="imp-setting-block">
          <div class="imp-setting-label">Discussion Timer</div>
          <div class="imp-seg-row">
            ${[
              { val: 0, label: "No Timer" },
              { val: 60, label: "60s" },
              { val: 90, label: "90s" },
              { val: 120, label: "2 min" },
              { val: 180, label: "3 min" },
            ]
              .map(
                (t) => `
              <button class="imp-seg-btn ${timerSec === t.val ? "is-active" : ""}" data-imp-timer="${t.val}" ${room.isHost ? "" : "disabled"}>${t.label}</button>`
              )
              .join("")}
          </div>
        </div>

        <div class="imp-setting-block">
          <div class="imp-setting-label">Voting Timer (min 30s)</div>
          <div class="imp-seg-row">
            ${[
              { val: 30, label: "30s" },
              { val: 45, label: "45s" },
              { val: 60, label: "60s" },
              { val: 90, label: "90s" },
              { val: 120, label: "2 min" },
            ]
              .map(
                (t) => `
              <button class="imp-seg-btn ${votingTimerSec === t.val ? "is-active" : ""}" data-imp-vote-timer="${t.val}" ${room.isHost ? "" : "disabled"}>${t.label}</button>`
              )
              .join("")}
          </div>
        </div>
      </div>
    </div>
  `;
  if (room.isHost) {
    const pack = packs.find((p) => p.id === selectedPack)?.name;
    const settingsLabel = [pack, `${impCount} ${impCount === 1 ? "imposter" : "imposters"}`].filter(Boolean).join(", ");
    return renderHostLobby(room, {
      startId: "imp-start-btn",
      startProblem: room.isPreview ? "" : lobbyPlayerRequirement(room),
      settingsLabel,
      settings: settingsMarkup,
    });
  }

  const joinUrl = buildJoinUrl(room.code);
  const qrSvg = window.renderQRSvg ? window.renderQRSvg(joinUrl, 170) : "";
  return `
    <section class="imp-lobby">
      <div class="panel-card imp-setup-card">
        <div class="imp-brand-row">
          <span class="imp-emoji">${esc(room.gameIcon || "🤫")}</span>
          <div>
            <h2>${esc(room.gameTitle || "Imposter Word")}</h2>
            ${me ? `<p>You're in, <strong>${esc(me.name)}</strong>!</p>` : ""}
          </div>
        </div>
        ${me ? "" : renderHostJoinCta(me, "Enter your name to play on this phone.")}
        <div class="imp-lobby-actions">
          <div class="imp-wait-note">Waiting for the host to start (${room.players.length} joined)</div>
        </div>
      </div>

      <div class="panel-card imp-roster-card">
        <div class="imp-roster-head">
          <h3>Players (${room.players.length}/40)</h3>
        </div>
        <div class="player-grid">
          ${
            room.players.length
              ? room.players
                  .map(
                    (p) => `
                <div class="player-chip ${p.connected ? "" : "disconnected"}">
                  <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                  <div class="player-meta">
                    <div class="player-name">${esc(p.name)}${p.id === state.clientId ? " (You)" : ""}</div>
                    <div class="player-sub">${p.score || 0} pts</div>
                  </div>
                </div>`
                  )
                  .join("")
              : `<div class="empty-note">Waiting for players to join… (Need at least 3 players)</div>`
          }
        </div>
      </div>
      ${typeof renderLobbyHowto === "function" ? renderLobbyHowto(room) : ""}

      <div class="panel-card imp-join-card">
        <div class="qr-box">${qrSvg}</div>
        <div class="qr-label">Scan QR or enter code</div>
        <div class="room-code-big">${esc(room.code)}</div>
        ${renderShareLinkBlock(room)}
        <div class="join-hint">Each player joins on their own phone to see their private role.</div>
      </div>
    </section>
  `;
}

function renderImposterPlay(room) {
  const imp = room.imposter || {};
  const subPhase = imp.subPhase || "clues";
  const playersById = {};
  room.players.forEach((p) => {
    playersById[p.id] = p;
  });
  const order = (imp.speakingOrder || []).map((id) => playersById[id]).filter(Boolean);
  const me = getMe();

  // 1. Clue Round (Zero spoilers on TV!)
  if (subPhase === "clues") {
    const showPrivateCard = me && (imp.viewerRole === "crew" || imp.viewerRole === "imposter");
    const myClue = me ? (imp.clues || {})[me.id] || "" : "";
    const activeSpeaker = order[imp.speakerIndex || 0] || order[0];
    const allCluesSubmitted = order.length > 0 && order.every((p) => Boolean((imp.clues || {})[p.id]));
    const isLastInOrder = order.length > 0 && me && order[order.length - 1].id === me.id;
    const lateNote = imp.viewerJoinedLate
      ? `<div class="imp-late-note">${isLastInOrder ? "You're in. You speak last." : "You're in for this round."}</div>`
      : "";

    return `
      <section class="imp-stage">
        <div class="imp-top-bar">
          <div class="imp-round-pill">Round ${room.round} • 1-Word Clue Round</div>
          <div class="imp-meta-pill">${imp.imposterCount === 2 ? "2 Imposters" : "1 Imposter"} hidden</div>
        </div>

        ${
          room.roundEndsAt
            ? `<div class="timer-wrap">
                 <div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div>
                 <div id="timer-num" class="timer-num">${room.settings.timerSeconds}s</div>
               </div>`
            : ""
        }

        ${
          showPrivateCard
            ? `<div class="panel-card imp-private-card ${impCardHidden ? "is-veiled" : imp.viewerRole === "imposter" ? "is-imposter" : "is-crew"}">
                 <div class="imp-private-head">
                   <span>${imp.viewerRole === "imposter" ? "🤫 Your Private Role (Keep Hidden!)" : "🔐 Your Secret Word (Keep Hidden!)"}</span>
                   <button id="imp-toggle-veil-btn" class="btn btn-ghost btn-sm">${impCardHidden ? "👁️ Show" : "🙈 Hide"}</button>
                 </div>
                 ${
                   impCardHidden
                     ? `<div class="imp-veiled-msg">Tap <strong>Show</strong> to peek at your role privately.</div>`
                     : imp.viewerRole === "imposter"
                     ? `<div class="imp-role-big is-imposter-text">YOU ARE THE IMPOSTER</div>
                        ${
                          imp.categoryName
                            ? `<div class="imp-cat-hint">Category Hint: <strong>${esc(imp.categoryIcon)} ${esc(imp.categoryName)}</strong></div>`
                            : `<div class="imp-cat-hint">No hint — listen to clues and act like you know the word!</div>`
                        }`
                     : `<div class="imp-role-big">${esc(imp.secretWord)}</div>
                        <div class="imp-cat-hint">Category: <strong>${esc(imp.categoryIcon)} ${esc(imp.categoryName)}</strong> • Give a 1-word clue without giving it away!</div>`
                 }
                 ${lateNote}
               </div>`
            : me && imp.viewerWaiting
            ? `<div class="panel-card imp-wait-card">
                 <div class="imp-wait-title">You're in for the next round!</div>
                 <div class="imp-wait-note">This round is already underway — wait for the next round to play.</div>
               </div>`
            : `<div class="panel-card imp-tv-banner">
                 <div class="imp-tv-icon">📺</div>
                 <div>
                   <strong>Spoiler-Free Display</strong>
                   <div class="imp-tv-sub">Secret word &amp; Imposter identity are hidden on this screen. Go around the room giving 1-word clues!</div>
                 </div>
               </div>`
        }

        ${
          me && !imp.viewerWaiting
            ? `<div class="panel-card imp-clue-card">
                 <div class="imp-clue-turn">${activeSpeaker?.id === me.id ? "Your turn" : activeSpeaker && !allCluesSubmitted ? `${esc(activeSpeaker.name)} is speaking` : "Your clue"}</div>
                 <form id="imp-clue-form" class="imp-clue-form">
                   <input id="imp-clue-input" class="text-input" type="text" maxlength="28" value="${esc(myClue)}" placeholder="One-word clue" aria-label="One-word clue" autocomplete="off" />
                   <button type="submit" class="btn btn-teal">${myClue ? "Update Clue" : "Post Clue"}</button>
                 </form>
               </div>`
            : ""
        }

        <div class="panel-card imp-order-card">
          <div class="imp-order-head">
            <div>
              <h3>Speaking Order</h3>
              ${allCluesSubmitted ? "<p>All clues are in! Discuss and start voting when ready.</p>" : ""}
            </div>
            ${
              room.isHost
                ? `<div class="imp-host-btns">
                     <button id="imp-next-speaker-btn" class="btn btn-ghost btn-sm">Next Speaker →</button>
                     <button id="imp-start-vote-btn" class="btn btn-gold">Start Voting →</button>
                   </div>`
                : ""
            }
          </div>

          <div class="imp-order-grid">
            ${order
              .map((p, idx) => {
                const isStart = p.id === imp.startPlayerId;
                const isActive = activeSpeaker && p.id === activeSpeaker.id;
                const clueText = (imp.clues || {})[p.id] || "";
                return `
                  <div class="imp-speaker-chip ${isActive ? "is-speaking" : ""}">
                    <div class="imp-order-num">${idx + 1}</div>
                    <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                    <div class="imp-speaker-meta">
                      <div class="imp-speaker-name">
                        ${esc(p.name)}${p.id === state.clientId ? " (You)" : ""}
                        ${isStart ? `<span class="imp-start-badge">🎤 Starts First</span>` : ""}
                      </div>
                      ${
                        clueText
                          ? `<div class="imp-clue-pill">“${esc(clueText)}”</div>`
                          : `<div class="imp-speaker-sub">${isActive ? "🔊 Speaking now" : "Ready"}</div>`
                      }
                    </div>
                  </div>`;
              })
              .join("")}
          </div>
        </div>
      </section>
    `;
  }

  // 2. Voting Phase (with live configurable voting timer >= 30s)
  if (subPhase === "voting") {
    const votingTimerSec = Math.max(30, Number(room.settings.votingTimerSeconds || 45));
    const waitingSet = new Set(imp.waitingPlayerIds || []);
    const votingPlayers = room.players.filter((p) => !waitingSet.has(p.id));
    return `
      <section class="imp-stage">
        ${
          room.roundEndsAt
            ? `<div class="timer-wrap">
                 <div class="timer-bar"><div id="timer-fill" class="timer-fill" style="width:100%"></div></div>
                 <div id="timer-num" class="timer-num">${votingTimerSec}s</div>
               </div>`
            : ""
        }
        <div class="panel-card imp-vote-card">
          <div class="imp-vote-head">
            <div>
              <div class="imp-round-pill">Round ${room.round} • Vote Out the Imposter</div>
              <h2>Who is the Imposter?</h2>
              <p class="imp-pass-sub">${imp.votedCount || 0} of ${imp.totalVoters || votingPlayers.length} players have voted • ${votingTimerSec}s voting window</p>
            </div>
            ${
              room.isHost
                ? `<button id="imp-finish-vote-btn" class="btn btn-gold">Reveal Votes Now →</button>`
                : ""
            }
          </div>

          ${
            me && imp.viewerWaiting
              ? `<div class="imp-wait-card">
                   <div class="imp-wait-title">You're in for the next round!</div>
                   <div class="imp-wait-note">Voting is already underway for this round. Wait for the next round to play.</div>
                 </div>`
              : me
              ? `<div class="imp-vote-grid">
                   ${votingPlayers
                     .map((p) => {
                       const isSelf = p.id === me.id;
                       const isPicked = imp.myVote === p.id;
                       const clueText = (imp.clues || {})[p.id] || "";
                       return `
                         <button class="imp-vote-btn ${isPicked ? "is-picked" : ""}" data-imp-vote-id="${esc(p.id)}" ${isSelf ? "disabled" : ""}>
                           <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                           <div class="imp-vote-info">
                             <span class="imp-vote-name">${esc(p.name)}${isSelf ? " (You)" : ""}</span>
                             ${clueText ? `<span class="imp-vote-clue">Clue: “${esc(clueText)}”</span>` : ""}
                           </div>
                           ${isPicked ? `<span class="imp-voted-check">✓ Voted</span>` : ""}
                         </button>`;
                     })
                     .join("")}
                 </div>`
              : `<div class="imp-tv-vote-status">
                   ${votingPlayers
                     .map(
                       (p) => `
                     <div class="player-chip ${p.voted ? "locked" : ""}">
                       <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
                       <div class="player-meta">
                         <div class="player-name">${esc(p.name)}</div>
                         <div class="player-sub">${p.voted ? "✓ Voted" : "Thinking…"}</div>
                       </div>
                     </div>`
                     )
                     .join("")}
                 </div>`
          }
        </div>
      </section>
    `;
  }

  // 3. Last-Chance Guess Phase (Imposter was caught!)
  if (subPhase === "last_chance") {
    const caught = playersById[imp.caughtImposterId];
    const canGuess = Boolean(me && me.id === imp.caughtImposterId);
    const canSkip = canGuess || room.isHost;

    return `
      <section class="imp-stage">
        <div class="panel-card imp-lastchance-card">
          <div class="imp-caught-badge">🚨 IMPOSTER CAUGHT!</div>
          <h2>${esc(caught ? caught.name : "The Imposter")} was voted out!</h2>
          <p class="imp-pass-sub">
            <strong>One Last Chance:</strong> If ${esc(caught ? caught.name : "the Imposter")} guesses the Secret Word right now, they <strong>steal the win (+4 pts)</strong>!
          </p>

          ${
            canGuess
              ? `<form id="imp-guess-form" class="imp-guess-form">
                   <input id="imp-guess-input" class="text-input" type="text" maxlength="60" placeholder="Type your guess for the Secret Word…" autocomplete="off" />
                   <button type="submit" class="btn btn-gold btn-lg">🎯 Lock In Guess</button>
                 </form>`
              : me && imp.viewerWaiting
              ? `<div class="imp-wait-note">You're in for the next round! Waiting for <strong>${esc(caught ? caught.name : "the Imposter")}</strong> to take their last-chance guess…</div>`
              : `<div class="imp-wait-note">Waiting for <strong>${esc(caught ? caught.name : "the Imposter")}</strong> to take their last-chance guess…</div>`
          }
          ${
            canSkip
              ? `<div class="imp-skip-row"><button id="imp-skip-guess-btn" class="btn btn-ghost btn-sm">Skip Guess (Crew Wins)</button></div>`
              : ""
          }
        </div>
      </section>
    `;
  }

  // 4. Round Result / Finished
  const isFinished = room.phase === "finished";
  const crewWon = imp.winnerSide === "crew";
  const reasonMap = {
    imposter_caught: "The Crew spotted the Imposter and blocked the last-chance guess!",
    imposter_stole_win: `The Imposter guessed the Secret Word (“${imp.lastChanceGuess || imp.secretWord}”) and STOLE THE WIN!`,
    imposter_escaped: "The Crew voted out an innocent player — the Imposter escaped!",
    vote_tie: "The vote ended in a tie — the Imposter slipped away!",
  };
  const imposterNames = (imp.imposterIds || []).map((id) => (playersById[id] ? playersById[id].name : id));
  const voteRows = Object.entries(imp.voteCounts || {}).sort((a, b) => b[1] - a[1]);

  return `
    <section class="imp-stage">
      <div class="panel-card imp-result-card ${crewWon ? "is-crew-win" : "is-imp-win"}">
        <div class="imp-result-badge">${crewWon ? "🎉 CREW WINS!" : imp.winReason === "imposter_stole_win" ? "😱 IMPOSTER STOLE THE WIN!" : "🕵️ IMPOSTER WINS!"}</div>
        <h2>${esc(reasonMap[imp.winReason] || "Round Complete!")}</h2>

        ${
          isFinished && (room.winners || []).length
            ? `<div class="imp-match-winner">🏆 Match Champion: <strong>${esc(room.winners.map((w) => w.name).join(" & "))}</strong> (${room.winners[0].score} pts)</div>`
            : ""
        }

        ${
          isFinished
            ? renderAfterGame(room, { playAgain: `<button id="imp-reset-btn" class="btn btn-gold btn-lg">Play Again</button>` })
            : ""
        }

        <div class="imp-reveal-grid">
          <div class="imp-reveal-box">
            <div class="imp-reveal-label">Secret Word</div>
            <div class="imp-reveal-val">${esc(imp.secretWord || "")}</div>
            <div class="imp-reveal-sub">${esc(imp.categoryIcon || "")} ${esc(imp.categoryName || "")}</div>
          </div>
          <div class="imp-reveal-box">
            <div class="imp-reveal-label">${imposterNames.length > 1 ? "Imposters" : "Imposter"}</div>
            <div class="imp-reveal-val is-imposter-text">${esc(imposterNames.join(", ") || "—")}</div>
            ${
              imp.lastChanceGuess
                ? `<div class="imp-reveal-sub">Last-chance guess: “${esc(imp.lastChanceGuess)}” ${imp.lastChanceCorrect ? "✅" : "❌"}</div>`
                : ""
            }
          </div>
        </div>

        ${
          voteRows.length
            ? `<div class="imp-vote-breakdown">
                 <div class="imp-reveal-label">Vote Tally</div>
                 <div class="imp-tally-chips">
                   ${voteRows
                     .map(([pid, cnt]) => {
                       const pl = playersById[pid];
                       const wasImp = (imp.imposterIds || []).includes(pid);
                       return `<span class="imp-tally-chip ${wasImp ? "is-imp" : ""}">${esc(pl ? pl.name : pid)}: <strong>${cnt}</strong> ${wasImp ? "🤫" : ""}</span>`;
                     })
                     .join("")}
                 </div>
               </div>`
            : ""
        }

        ${
          isFinished
            ? ""
            : `<div class="host-controls imp-result-actions${room.isHost ? " host-next" : ""}">
                 ${
                   room.isHost
                     ? `<button id="imp-next-round-btn" class="btn btn-gold btn-lg">Next Round →</button>
                        <button id="imp-reset-btn" class="btn btn-ghost">Back to Lobby</button>`
                     : `<div class="imp-wait-note">Waiting for Host to start the next round…</div>`
                 }
               </div>`
        }
      </div>

      <div class="panel-card">
        <h3>Scoreboard</h3>
        ${renderLeaderboard(room)}
      </div>
    </section>
  `;
}

function bindImposterEvents(room) {
  if (room.phase === "finished") bindAfterGameEvents(room);
  bindShareLinkEvents(room);
  bindHostJoinForm();
  if (typeof bindSimulatePlayersButton === "function") bindSimulatePlayersButton();

  document.querySelectorAll("[data-kick-id]").forEach((btn) => {
    btn.addEventListener("click", () => sendAction({ type: "kick_player", playerId: btn.dataset.kickId }));
  });

  document.querySelectorAll("[data-imp-pack]").forEach((btn) => {
    btn.addEventListener("click", () => sendAction({ type: "imp_update_settings", pack: btn.dataset.impPack }));
  });

  document.querySelectorAll("[data-imp-count]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "imp_update_settings", imposterCount: Number(btn.dataset.impCount) })
    );
  });

  document.querySelectorAll("[data-imp-hint]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "imp_update_settings", imposterHint: btn.dataset.impHint === "true" })
    );
  });

  document.querySelectorAll("[data-imp-timer]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "imp_update_settings", timerSeconds: Number(btn.dataset.impTimer) })
    );
  });

  document.querySelectorAll("[data-imp-vote-timer]").forEach((btn) => {
    btn.addEventListener("click", () =>
      sendAction({ type: "imp_update_settings", votingTimerSeconds: Number(btn.dataset.impVoteTimer) })
    );
  });

  const startBtn = document.getElementById("imp-start-btn");
  if (startBtn) {
    startBtn.addEventListener("click", () => {
      impCardHidden = false;
      sendAction({ type: "start_game" });
    });
  }

  const toggleVeilBtn = document.getElementById("imp-toggle-veil-btn");
  if (toggleVeilBtn) {
    toggleVeilBtn.addEventListener("click", () => {
      impCardHidden = !impCardHidden;
      render();
    });
  }

  const nextSpeakerBtn = document.getElementById("imp-next-speaker-btn");
  if (nextSpeakerBtn) {
    nextSpeakerBtn.addEventListener("click", () => sendAction({ type: "imp_advance_speaker" }));
  }

  const startVoteBtn = document.getElementById("imp-start-vote-btn");
  if (startVoteBtn) {
    startVoteBtn.addEventListener("click", () => sendAction({ type: "imp_start_voting" }));
  }

  const clueForm = document.getElementById("imp-clue-form");
  if (clueForm) {
    clueForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("imp-clue-input");
      const clue = (input ? input.value : "").trim();
      if (!clue) return;
      const resp = await sendAction({ type: "imp_submit_clue", clue });
      if (resp && resp.ok) showToast("Clue shared");
    });
  }

  document.querySelectorAll("[data-imp-vote-id]").forEach((btn) => {
    btn.addEventListener("click", () => sendAction({ type: "imp_cast_vote", targetId: btn.dataset.impVoteId }));
  });

  const finishVoteBtn = document.getElementById("imp-finish-vote-btn");
  if (finishVoteBtn) {
    finishVoteBtn.addEventListener("click", () => sendAction({ type: "imp_finish_voting" }));
  }

  const guessForm = document.getElementById("imp-guess-form");
  if (guessForm) {
    guessForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("imp-guess-input");
      const guess = (input ? input.value : "").trim();
      if (!guess) return;
      await sendAction({ type: "imp_last_chance_guess", guess });
    });
  }

  const skipGuessBtn = document.getElementById("imp-skip-guess-btn");
  if (skipGuessBtn) {
    skipGuessBtn.addEventListener("click", () => sendAction({ type: "imp_skip_guess" }));
  }

  const nextRoundBtn = document.getElementById("imp-next-round-btn");
  if (nextRoundBtn) {
    nextRoundBtn.addEventListener("click", () => {
      impCardHidden = false;
      sendAction({ type: "next_round" });
    });
  }

  const resetBtn = document.getElementById("imp-reset-btn");
  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      const ctx = typeof getClientContext === "function" ? getClientContext() : {};
      sendAction({ type: "reset_game", ...ctx });
    });
  }
}
