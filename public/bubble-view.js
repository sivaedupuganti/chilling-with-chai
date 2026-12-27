// Bubble Hop screens (the solo game itself is in bubble-hop.js).

// --- Views: Arcade Hub ---
let activeBubbleGame = null;
let bubbleKeyHandler = null;

function stopBubbleGame() {
  if (activeBubbleGame) {
    activeBubbleGame.destroy();
    activeBubbleGame = null;
  }
  if (bubbleKeyHandler) {
    window.removeEventListener("keydown", bubbleKeyHandler);
    bubbleKeyHandler = null;
  }
}

function renderBubbleView() {
  return `
    <section class="bubble-stage">
      <div class="bubble-hud">
        <div>Words: <span id="bh-popped">0</span>/25</div>
        <div>Score: <span id="bh-score">0</span></div>
        <div>Best: <span id="bh-best">0</span></div>
        <div>Lvl: <span id="bh-level">1</span></div>
        <div>Streak: <span id="bh-streak">0</span></div>
        <div id="bh-lives" style="font-size:1.15rem;">❤️❤️❤️</div>
        <button id="btn-bh-exit" class="btn btn-ghost btn-sm" style="min-height:36px;">← Arcade</button>
      </div>

      <div class="bubble-canvas-wrap">
        <canvas id="bubble-canvas"></canvas>
        <div id="bh-overlay" class="bubble-overlay">
          <h2>🫧 Bubble Hop</h2>
          <p style="max-width:420px; color:var(--ink-soft); margin:0;">
            Your stick figure stands on top of each floating bubble. Type the word inside before it pops!
          </p>
          <button id="btn-bh-start" class="btn btn-gold btn-lg">Start Game</button>
        </div>
      </div>

      <div class="bubble-input-bar">
        <input
          id="bh-mobile-input"
          class="dry-erase-input"
          type="text"
          placeholder="Type here (or just use keyboard)..."
          autocomplete="off"
          autocorrect="off"
          autocapitalize="characters"
          spellcheck="false"
        />
      </div>
    </section>
  `;
}

async function mountBubbleGame() {
  stopBubbleGame();
  let words = null;
  let bhOptions = {};
  try {
    const { ok, data } = await apiFetch("/api/arcade/game?id=bubble-hop");
    if (ok && data?.game?.content?.words) words = data.game.content.words;
    if (ok && data?.game?.settings?.bubbleColorMode) {
      bhOptions.bubbleColorMode = data.game.settings.bubbleColorMode;
    }
  } catch {}

  const canvas = document.getElementById("bubble-canvas");
  const overlay = document.getElementById("bh-overlay");
  const startBtn = document.getElementById("btn-bh-start");
  const mobileInput = document.getElementById("bh-mobile-input");
  if (!canvas || !window.BubbleHopGame) return;

  const updateHud = (info) => {
    const set = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
    set("bh-popped", info.popped);
    set("bh-score", info.score);
    set("bh-best", info.best);
    set("bh-level", info.level);
    set("bh-streak", info.streak);
    const livesEl = document.getElementById("bh-lives");
    if (livesEl) livesEl.textContent = "❤️".repeat(Math.max(0, info.lives)) + "🖤".repeat(Math.max(0, 3 - info.lives));
    if (mobileInput && mobileInput.value.toUpperCase() !== info.typed) {
      mobileInput.value = info.typed;
    }
    if (info.gameOver && overlay) {
      overlay.classList.remove("hidden");
      overlay.innerHTML = `
        <h2>${info.won ? "🎉 You Win!" : "Bubble Popped!"}</h2>
        <p style="margin:0; font-size:1.2rem; font-weight:800;">
          Score: ${info.score} • Best: ${info.best}
        </p>
        <p style="margin:0; color:var(--text-muted);">
          Popped ${info.popped}/${info.wordLimit || 25} words • Max streak ${info.maxStreak}
        </p>
        <button id="btn-bh-restart" class="btn btn-gold btn-lg">Play Again</button>
      `;
      document.getElementById("btn-bh-restart")?.addEventListener("click", () => {
        overlay.classList.add("hidden");
        activeBubbleGame.start();
        mobileInput?.focus();
      });
    }
  };

  activeBubbleGame = new window.BubbleHopGame(canvas, { onUpdate: updateHud }, words, bhOptions);

  const startGame = () => {
    window.soundFX.init();
    overlay?.classList.add("hidden");
    activeBubbleGame.start();
    mobileInput?.focus();
  };
  startBtn?.addEventListener("click", startGame);

  document.getElementById("btn-bh-exit")?.addEventListener("click", () => {
    stopBubbleGame();
    state.view = "arcade";
    render();
  });

  mobileInput?.addEventListener("input", () => {
    if (!activeBubbleGame || !activeBubbleGame.running) {
      mobileInput.value = "";
      return;
    }
    const val = mobileInput.value.toUpperCase().replace(/[^A-Z]/g, "");
    if (val.length > activeBubbleGame.typed.length) {
      const ch = val[val.length - 1];
      activeBubbleGame.handleChar(ch);
    } else if (val.length < activeBubbleGame.typed.length) {
      activeBubbleGame.handleBackspace();
    }
    mobileInput.value = activeBubbleGame.typed;
  });

  bubbleKeyHandler = (e) => {
    if (state.view !== "bubble" || !activeBubbleGame) return;
    if (window.ChaiFeedback?.isDrawerOpen()) return;
    if (e.target && e.target.id === "bh-mobile-input") return;
    if (e.key === "Enter" && !activeBubbleGame.running) {
      startGame();
      return;
    }
    if (e.key === "Backspace") {
      activeBubbleGame.handleBackspace();
      return;
    }
    if (/^[a-zA-Z]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      activeBubbleGame.handleChar(e.key);
    }
  };
  window.addEventListener("keydown", bubbleKeyHandler);
}

function renderStickSvg(color, eliminated = false) {
  return `
    <svg width="46" height="44" viewBox="0 0 46 44" aria-hidden="true" style="display:block; margin-bottom:-4px; color:var(--ink);">
      <circle cx="23" cy="9" r="7" fill="${esc(eliminated ? "#94a3b8" : color)}" stroke="currentColor" stroke-width="2"/>
      <line x1="23" y1="16" x2="23" y2="31" stroke="currentColor" stroke-width="3.2" stroke-linecap="round"/>
      <line x1="23" y1="21" x2="11" y2="${eliminated ? 28 : 16}" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
      <line x1="23" y1="21" x2="35" y2="${eliminated ? 28 : 16}" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
      <line x1="23" y1="31" x2="15" y2="42" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
      <line x1="23" y1="31" x2="31" y2="42" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
    </svg>
  `;
}

function renderBubbleMultiplayer(room) {
  const me = getMe();
  const aliveCount = room.players.filter((p) => !p.eliminated).length;
  const isSpectator = !me;

  if (isSpectator || me.eliminated) {
    return `
      <section class="stage-stack">
        <div class="reveal-banner">
          <h2>🫧 Last Stick Standing</h2>
          <p>${aliveCount} of ${room.players.length} stick figures still standing!${me?.eliminated ? " You fell — cheer on the remaining players!" : ""}</p>
        </div>
        <div class="arena-grid">
          ${room.players
            .map(
              (p) => `
            <div class="arena-card ${p.eliminated ? "eliminated" : ""}" style="border-color:${esc(p.eliminated ? "var(--border)" : p.color)}">
              <div class="arena-meta">
                <span style="color:var(--ink);">${esc(p.name)}</span>
                <span>${p.eliminated ? "OUT" : "❤️".repeat(Math.max(0, p.lives))}</span>
              </div>
              <div class="arena-stick-wrap">
                ${renderStickSvg(p.color, p.eliminated)}
                <div class="arena-bubble-circle">${p.eliminated ? "POPPED!" : esc(p.currentWord || "...")}</div>
              </div>
              <div class="arena-meta">
                <span>Score: ${p.score}</span>
                <span>${p.popped || 0} popped${p.streak >= 3 ? ` • 🔥${p.streak}` : ""}</span>
              </div>
            </div>
          `
            )
            .join("")}
        </div>
      </section>
    `;
  }

  return `
    <section class="bubble-stage">
      <div class="bubble-hud">
        <div>Words: <span id="bh-mp-popped">${me.popped || 0}</span>/${room.settings.targetScore || 25}</div>
        <div>Score: <span id="bh-mp-score">${me.score}</span></div>
        <div>Streak: <span id="bh-mp-streak">${me.streak || 0}</span></div>
        <div>${"❤️".repeat(Math.max(0, me.lives))}${"🖤".repeat(Math.max(0, 3 - me.lives))}</div>
        <div class="pill pill-round">${aliveCount} alive</div>
      </div>
      <div class="bubble-canvas-wrap">
        <canvas id="bubble-mp-canvas"></canvas>
      </div>
      <div class="bubble-input-bar">
        <input
          id="bh-mp-input"
          class="dry-erase-input"
          type="text"
          placeholder="Type the word inside the bubble..."
          autocomplete="off"
          autocorrect="off"
          autocapitalize="characters"
          spellcheck="false"
        />
      </div>
      <div id="bh-mp-opponents" class="player-grid">
        ${room.players
          .map(
            (p) => `
          <div class="player-chip ${p.eliminated ? "disconnected" : ""}">
            <div class="avatar-dot" style="background:${esc(p.color)}">${esc(initials(p.name))}</div>
            <div class="player-meta">
              <div class="player-name">${esc(p.name)}</div>
              <div class="player-sub">${p.eliminated ? "OUT" : `${"❤️".repeat(Math.max(0, p.lives))} • ${p.score} pts`}</div>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    </section>
  `;
}

let mpBubbleWord = "";

function mountBubbleMultiplayer() {
  const room = state.room;
  const me = getMe();
  const canvas = document.getElementById("bubble-mp-canvas");
  const mobileInput = document.getElementById("bh-mp-input");
  if (!room || !me || me.eliminated || !canvas || !window.BubbleHopGame) {
    stopBubbleGame();
    mpBubbleWord = "";
    return;
  }

  if (!activeBubbleGame || activeBubbleGame.canvas !== canvas) {
    stopBubbleGame();
    mpBubbleWord = me.currentWord || "BUBBLE";
    activeBubbleGame = new window.BubbleHopGame(canvas, {
      onPop: ({ bonus }) => {
        sendAction({ type: "bubble_pop", bonus });
      },
      onBurst: () => {
        sendAction({ type: "bubble_burst" });
      },
      onUpdate: (info) => {
        if (mobileInput && mobileInput.value.toUpperCase() !== info.typed) {
          mobileInput.value = info.typed;
        }
      },
    }, null, { bubbleColorMode: room.settings?.bubbleColorMode || "classic" });
    activeBubbleGame.startWithWord(mpBubbleWord, me.bubbleDuration || 8);

    mobileInput?.addEventListener("input", () => {
      if (!activeBubbleGame || !activeBubbleGame.running) {
        mobileInput.value = "";
        return;
      }
      const val = mobileInput.value.toUpperCase().replace(/[^A-Z]/g, "");
      if (val.length > activeBubbleGame.typed.length) {
        activeBubbleGame.handleChar(val[val.length - 1]);
      } else if (val.length < activeBubbleGame.typed.length) {
        activeBubbleGame.handleBackspace();
      }
      mobileInput.value = activeBubbleGame.typed;
    });
    mobileInput?.focus();

    bubbleKeyHandler = (e) => {
      if (!state.room || state.room.template !== "bubble-pop" || !activeBubbleGame) return;
      if (e.target && e.target.id === "bh-mp-input") return;
      if (e.key === "Backspace") activeBubbleGame.handleBackspace();
      else if (/^[a-zA-Z]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
        activeBubbleGame.handleChar(e.key);
      }
    };
    window.addEventListener("keydown", bubbleKeyHandler);
  } else if (me.currentWord && me.currentWord !== mpBubbleWord) {
    mpBubbleWord = me.currentWord;
    activeBubbleGame.setTargetWord(me.currentWord, me.bubbleDuration || 8);
  }
}
