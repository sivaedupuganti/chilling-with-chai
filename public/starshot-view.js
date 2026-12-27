// Shooting Stars screens (the launch animation is in starshot.js).

let activeStarshotLaunch = null;
let activeStarshotKey = "";

function stopStarshotLaunch() {
  if (activeStarshotLaunch) {
    activeStarshotLaunch.destroy();
    activeStarshotLaunch = null;
  }
  activeStarshotKey = "";
}

const STARSHOT_TIER_META = {
  supernova: { icon: "🌟", label: "Supernova!", pts: 100 },
  interplanetary: { icon: "🪐", label: "Interplanetary", pts: 85 },
  lunar: { icon: "🌙", label: "Lunar Orbit", pts: 60 },
  low_orbit: { icon: "🛰️", label: "Low Orbit", pts: 30 },
  stratosphere: { icon: "✈️", label: "Stratosphere Trap", pts: 15 },
  liftoff: { icon: "☁️", label: "Liftoff", pts: 10 },
  scrubbed: { icon: "💨", label: "Launch Scrubbed", pts: 0 },
};

function renderStarshotResultCards(room) {
  const results = room.starshotResults || [];
  const maxAlt = Math.max(0, ...results.map((r) => Number(r.altitude || 0)));
  const tierOrder = ["supernova", "interplanetary", "lunar", "low_orbit", "stratosphere", "liftoff", "scrubbed"];

  return results
    .map((r) => {
      const meta = STARSHOT_TIER_META[r.tier] || STARSHOT_TIER_META.scrubbed;
      const isValidating = Boolean(r.validating);
      const isFarthest = !isValidating && maxAlt > 0 && Number(r.altitude || 0) === maxAlt;
      const displayAns = r.matched
        ? r.canonical || r.rawAnswer
        : r.rawAnswer || "(No answer)";
      const spellHtml = r.spellCorrected
        ? `<div class="ss-spell-pill">✨ Spell-corrected from "${esc(r.rawAnswer)}"</div>`
        : "";
      const liveBadgeHtml = isValidating
        ? `<span class="ss-validating-pill">🛰️ Verifying accuracy…</span>`
        : r.liveVerified
        ? `<span class="ss-live-verified-pill">🛰️ Live Verified</span>`
        : "";
      const reasonHtml =
        !isValidating && r.validationReason
          ? `<div class="ss-reason-line">${esc(r.validationReason)}</div>`
          : "";
      const sharedHtml =
        r.matched && Number(r.sharedCount || 1) > 1
          ? `<span class="ss-shared-pill">👯 Same Orbit (${r.sharedCount})</span>`
          : "";
      const overrideHtml = room.isHost
        ? `<div class="ss-override-wrap">
             <span>Judge:</span>
             <select id="ss-override-${esc(r.playerId)}" class="ss-override-select" data-ss-override="${esc(r.playerId)}">
               ${tierOrder
                 .map((tid) => {
                   const m = STARSHOT_TIER_META[tid];
                   return `<option value="${tid}" ${r.tier === tid ? "selected" : ""}>${m.icon} ${m.label} (+${m.pts})</option>`;
                 })
                 .join("")}
             </select>
             ${
               !r.matched && !isValidating && r.rawAnswer
                 ? `<button type="button" class="btn btn-ghost btn-sm ss-reval-btn" data-ss-revalidate="${esc(r.playerId)}" title="Run live fact-check">🛰️ Verify</button>`
                 : ""
             }
           </div>`
        : "";
      return `
        <div class="ss-result-card tier-${esc(isValidating ? "lunar" : r.tier)} ${isFarthest ? "is-farthest" : ""} ${isValidating ? "is-validating" : ""}">
          <div class="ss-res-head">
            <div class="ss-res-player">
              <div class="avatar-dot" style="background:${esc(r.playerColor)}">${esc(initials(r.playerName))}</div>
              <div>
                <div class="ss-res-name">${isFarthest ? "👑 " : ""}${esc(r.playerName)}</div>
                <div class="ss-res-zone">${isValidating ? "Scanning live…" : `${esc(r.zone || "Launchpad")} · ${Number(r.altitude || 0).toLocaleString()} km`}</div>
              </div>
            </div>
            <div class="ss-res-score">
              ${
                isValidating
                  ? `<span class="ss-validating-pill">📡 Checking…</span>`
                  : `<span class="ss-tier-pill tier-${esc(r.tier)}">${meta.icon} ${esc(r.tierLabel || meta.label)}</span>`
              }
              <strong>${isValidating ? "…" : `+${Number(r.points || 0)} pts`}</strong>
            </div>
          </div>
          <div class="ss-res-answer">
            <span class="ss-ans-main">${esc(displayAns)}</span>
            ${liveBadgeHtml}
            ${sharedHtml}
            ${r.overridden ? `<span class="ss-shared-pill">⚖️ Host Ruling</span>` : ""}
          </div>
          ${spellHtml}
          ${reasonHtml}
          ${overrideHtml}
        </div>
      `;
    })
    .join("");
}

function renderStarshotReveal(room) {
  const pr = room.currentPrompt || {};
  return `
    <section class="stage-stack ss-reveal-stage">
      <div class="ss-reveal-header">
        <div>
          <div class="ss-prompt-meta" style="margin-bottom:4px;">
            <span class="ss-cat-pill">🌠 ${esc(pr.category || "Shooting Stars")}</span>
            <span class="pill pill-code">Launch #${room.round} Reveal</span>
          </div>
          <h2 class="ss-reveal-question">${esc(pr.text || "")}</h2>
        </div>
        <div class="ss-reveal-actions">
          <button id="btn-ss-replay" class="btn btn-ghost btn-sm" type="button">↻ Replay Launch</button>
        </div>
      </div>

      <div class="ss-launch-stage">
        <canvas id="starshot-canvas" class="ss-launch-canvas"></canvas>
      </div>

      <div id="ss-results-list" class="ss-results-grid">
        ${renderStarshotResultCards(room)}
      </div>

      <div class="host-controls">
        ${
          room.isHost
            ? (() => {
                const pendingCnt = (room.starshotResults || []).filter((r) => r.validating).length;
                return `<button id="btn-lock-scores" class="btn btn-gold btn-lg">${
                  pendingCnt > 0
                    ? `🛰️ Verifying ${pendingCnt}… (Award Now →)`
                    : "Award Launch Points →"
                }</button>`;
              })()
            : `<span class="pill pill-round">Waiting for host to award points…</span>`
        }
      </div>
    </section>
  `;
}

// Replaces only the cards that changed and never moves the others, so a judge's open menu stays open.
function updateStarshotResultCards(listEl) {
  const next = document.createElement("div");
  next.innerHTML = renderStarshotResultCards(state.room);
  const kept = new Map([...listEl.children].map((card) => [card.outerHTML, card]));
  const cards = [...next.children].map((card) => {
    const same = kept.get(card.outerHTML);
    if (!same) bindStarshotOverrideEvents(card);
    return same || card;
  });
  [...listEl.children].filter((card) => !cards.includes(card)).forEach((card) => card.remove());
  let at = listEl.firstElementChild;
  for (const card of cards) {
    if (card === at) at = at.nextElementSibling;
    else listEl.insertBefore(card, at);
  }
}

function bindStarshotOverrideEvents(root = document) {
  root.querySelectorAll("[data-ss-override]").forEach((sel) => {
    sel.addEventListener("change", () => {
      sendAction({
        type: "starshot_override_tier",
        playerId: sel.dataset.ssOverride,
        tier: sel.value,
      });
    });
  });
  root.querySelectorAll("[data-ss-revalidate]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendAction({
        type: "starshot_revalidate",
        playerId: btn.dataset.ssRevalidate,
      });
    });
  });
}
