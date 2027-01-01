(() => {
  // Seamless in-game "Help Me Improve" Drawer + Full Open Requests Board
  // Lives in its own overlay root (#feedback-drawer-root) so live SSE game renders never disturb typing.

  const fbState = {
    drawerOpen: false,
    kind: "feature", // 'feature' | 'bug'
    message: "",
    contextItems: [], // [{ key, label, icon, chipText, detailText, raw, included }]
    similarMatches: [],
    similarLoading: false,
    submitting: false,
    result: null, // { action, autoUpvoted, issue, message }
    lastSubmittedPayload: null,
    askedAbout: "", // the note for which the player was shown a match on sending
    liveGameNotice: "",
    // Open requests board state (/feedback)
    issues: [],
    issuesLoading: false,
    issuesLoaded: false,
    browseFilter: "all", // 'all' | 'feature' | 'bug'
    browseSort: "votes", // 'votes' | 'newest'
    browseQuery: "",
    upvotingIds: new Set(),
  };

  let similarDebounceTimer = null;
  let lastSimilarReqId = 0;

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function getClientId() {
    return (typeof window.ChaiGetClientId === "function" && window.ChaiGetClientId()) || "";
  }

  function showToast(msg, isError = false) {
    if (typeof window.ChaiShowToast === "function") {
      window.ChaiShowToast(msg, isError);
    }
  }

  function splitMessageIntoTitleAndDetails(raw) {
    const clean = String(raw || "").trim();
    if (!clean) return { title: "", details: "" };
    const lines = clean.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const firstLine = lines[0] || clean;

    let title = firstLine;
    if (title.length > 96) {
      const sent = title.match(/^(.{18,96}?[.!?])(?:\s|$)/);
      if (sent) {
        title = sent[1].trim();
      } else {
        const cut = title.slice(0, 96);
        const lastSpace = cut.lastIndexOf(" ");
        title = (lastSpace > 36 ? cut.slice(0, lastSpace) : cut).trim();
      }
    }

    const hasMore = lines.length > 1 || clean.length > title.length + 2;
    return { title, details: hasMore ? clean : "" };
  }

  function parseBrowserSummary() {
    const ua = navigator.userAgent || "";
    let os = "Desktop";
    if (/iPhone|iPad|iPod/i.test(ua)) os = "iOS";
    else if (/Android/i.test(ua)) os = "Android";
    else if (/Mac OS X/i.test(ua)) os = "macOS";
    else if (/Windows/i.test(ua)) os = "Windows";
    else if (/Linux/i.test(ua)) os = "Linux";

    let browser = "Browser";
    if (/Edg\//i.test(ua)) browser = "Edge";
    else if (/CriOS|Chrome\//i.test(ua) && !/Edg\//i.test(ua)) browser = "Chrome";
    else if (/Firefox|FxiOS/i.test(ua)) browser = "Firefox";
    else if (/Safari\//i.test(ua) && !/Chrome|CriOS/i.test(ua)) browser = "Safari";

    return `${browser} · ${os}`;
  }

  function formatPhaseLabel(phase) {
    const map = {
      lobby: "Lobby",
      writing: "Playing",
      voting: "Voting",
      reveal: "Reveal",
      scored: "Scoreboard",
      finished: "Finished",
    };
    return map[String(phase || "").toLowerCase()] || phase || "";
  }

  function buildContextItems(raw) {
    const ctx = raw || {};
    const items = [];

    // 1. Game (only when actually in or joining a game)
    if (ctx.gameTitle || ctx.gameId) {
      const label = ctx.gameTitle || ctx.gameId;
      items.push({
        key: "game",
        label: "Game",
        icon: "🎮",
        chipText: label,
        detailText: `Game: ${label}`,
        raw: { gameId: ctx.gameId || "", gameTitle: ctx.gameTitle || "", template: ctx.template || "" },
        included: true,
      });
    }

    // 2. Role, phase & round (only when in an active game)
    if (ctx.role || ctx.phase) {
      const parts = [];
      if (ctx.role) parts.push(ctx.role);
      const ph = formatPhaseLabel(ctx.phase);
      if (ph) parts.push(ph);
      if (ctx.round && Number(ctx.round) > 0) parts.push(`R${ctx.round}`);
      if (parts.length) {
        items.push({
          key: "phase",
          label: "Role & stage",
          icon: "📍",
          chipText: parts.join(" · "),
          detailText: `Role & stage: ${parts.join(" · ")}`,
          raw: { role: ctx.role || "", phase: ctx.phase || "", round: ctx.round || 0 },
          included: true,
        });
      }
    }

    // 3. Number of players (only when in a room with players)
    if (ctx.playerCount !== undefined && ctx.playerCount !== null && Number(ctx.playerCount) > 0) {
      const n = Number(ctx.playerCount);
      items.push({
        key: "players",
        label: "Players",
        icon: "👥",
        chipText: `${n} player${n === 1 ? "" : "s"}`,
        detailText: `Players in room: ${n}`,
        raw: { playerCount: n },
        included: true,
      });
    }

    // 4. Browser, OS & viewport size (always useful for layout/audio/input fixes)
    const browserStr = ctx.device || parseBrowserSummary();
    const vp = ctx.viewport || `${window.innerWidth}×${window.innerHeight}`;
    items.push({
      key: "browser",
      label: "Browser",
      icon: "🌐",
      chipText: `${browserStr} (${vp})`,
      detailText: `Browser & screen: ${browserStr} (${vp})`,
      raw: { device: browserStr, viewport: vp },
      included: true,
    });

    // 5. Active public prompt (only during an active round — never secret answers/keys)
    if (ctx.promptText) {
      const shortP = ctx.promptText.length > 36 ? ctx.promptText.slice(0, 36) + "…" : ctx.promptText;
      items.push({
        key: "prompt",
        label: "Active prompt",
        icon: "💬",
        chipText: `"${shortP}"`,
        detailText: `Active prompt: "${ctx.promptText}"`,
        raw: { promptText: ctx.promptText },
        included: true,
      });
    }

    // 6. Room code (only when in a room — easily removable for privacy)
    if (ctx.roomCode) {
      items.push({
        key: "room",
        label: "Room code",
        icon: "🔑",
        chipText: `Room ${ctx.roomCode}`,
        detailText: `Room code: ${ctx.roomCode}`,
        raw: { roomCode: ctx.roomCode },
        included: true,
      });
    }

    // 7. Captured client runtime errors (only shown if errors actually occurred)
    if (Array.isArray(ctx.recentErrors) && ctx.recentErrors.length > 0) {
      items.push({
        key: "errors",
        label: "Captured errors",
        icon: "⚠️",
        chipText: `${ctx.recentErrors.length} error log${ctx.recentErrors.length === 1 ? "" : "s"}`,
        detailText: `Recent error: ${ctx.recentErrors[ctx.recentErrors.length - 1]}`,
        raw: { recentErrors: ctx.recentErrors.slice(-5) },
        included: true,
      });
    }

    return items;
  }

  function refreshContextSnapshot() {
    const raw = typeof window.ChaiContextProvider === "function" ? window.ChaiContextProvider() : {};
    const prevIncluded = Object.fromEntries((fbState.contextItems || []).map((it) => [it.key, it.included]));
    const next = buildContextItems(raw);
    for (const it of next) {
      if (it.key in prevIncluded) it.included = prevIncluded[it.key];
    }
    fbState.contextItems = next;
    return raw;
  }

  function collectSelectedContext() {
    const out = {};
    for (const it of fbState.contextItems) {
      if (!it.included) continue;
      Object.assign(out, it.raw);
    }
    return out;
  }

  function currentGameHint() {
    const gameItem = fbState.contextItems.find((i) => i.key === "game" && i.included);
    return (gameItem && gameItem.raw?.gameTitle) || "";
  }

  function relativeTime(iso) {
    if (!iso) return "";
    const ts = Date.parse(iso);
    if (!Number.isFinite(ts)) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (diffSec < 60) return "just now";
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
    const days = Math.floor(diffSec / 86400);
    if (days < 30) return `${days}d ago`;
    return new Date(ts).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  async function apiJson(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const res = await fetch(url, { ...options, headers });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async function loadOpenIssues(forceRefresh = false) {
    fbState.issuesLoading = true;
    refreshVisibleSurfaces(false);
    const cid = getClientId();
    const qs = new URLSearchParams();
    if (cid) qs.set("clientId", cid);
    if (forceRefresh) qs.set("refresh", "1");
    try {
      const { ok, data } = await apiJson(`/api/feedback/issues?${qs.toString()}`);
      if (ok && data) {
        fbState.issues = data.issues || [];
        fbState.issuesLoaded = true;
      }
    } catch {}
    fbState.issuesLoading = false;
    refreshVisibleSurfaces(false);
    updateOpenCountBadge();
  }

  function updateOpenCountBadge() {
    const badge = document.getElementById("feedback-nav-count");
    if (badge) {
      const cnt = fbState.issues.length;
      badge.textContent = cnt > 0 ? String(cnt) : "";
      badge.classList.toggle("hidden", cnt <= 0);
    }
  }

  function scheduleSimilarCheck(isHubView = false) {
    clearTimeout(similarDebounceTimer);
    const { title, details } = splitMessageIntoTitleAndDetails(fbState.message);
    if (title.length < 3) {
      if (fbState.similarMatches.length || fbState.similarLoading) {
        fbState.similarMatches = [];
        fbState.similarLoading = false;
        patchSimilarSlot(isHubView);
      }
      return;
    }
    similarDebounceTimer = setTimeout(async () => {
      if (fbState.askedAbout && fbState.askedAbout === fbState.message) return;
      const reqId = ++lastSimilarReqId;
      fbState.similarLoading = true;
      const qs = new URLSearchParams({
        kind: fbState.kind,
        title,
        details: details.slice(0, 240),
        game: currentGameHint(),
        clientId: getClientId(),
      });
      try {
        const { ok, data } = await apiJson(`/api/feedback/similar?${qs.toString()}`);
        if (reqId !== lastSimilarReqId || (fbState.askedAbout && fbState.askedAbout === fbState.message)) return;
        fbState.similarMatches = ok && Array.isArray(data?.matches) ? data.matches : [];
      } catch {
        if (reqId !== lastSimilarReqId) return;
        fbState.similarMatches = [];
      }
      fbState.similarLoading = false;
      patchSimilarSlot(isHubView);
    }, 450);
  }

  function renderSimilarPreviewHtml(prefix) {
    if (!fbState.similarMatches.length) return "";

    const top = fbState.similarMatches.slice(0, 3);
    const hasAuto = top.some((m) => m.autoMatch);
    const voted = top.some((m) => m.autoMatch && m.upvotedByMe);
    return `
      <div class="fb-similar-box ${hasAuto ? "is-auto" : ""}">
        <div class="fb-similar-head">
          <span>${
            voted
              ? "You voted for this. Add your note to it, or send yours as a new request."
              : hasAuto
              ? "Same as this? Upvote it. If not, send yours as a new request."
              : "Similar open requests"
          }</span>
        </div>
        <div class="fb-similar-list">
          ${top
            .map((m) => {
              const busy = fbState.upvotingIds.has(m.id);
              return `
                <div class="fb-similar-row">
                  <div class="fb-similar-meta">
                    <span class="fb-kind-dot ${m.kind === "bug" ? "is-bug" : "is-feature"}">${m.kind === "bug" ? "Bug" : "Idea"}</span>
                    <span class="fb-similar-title" title="${esc(m.title)}">${esc(m.title)}</span>
                  </div>
                  <button type="button" class="fb-mini-upvote ${m.upvotedByMe ? "is-voted" : ""}" data-fb-similar-upvote="${esc(m.id)}" data-fb-prefix="${prefix}" ${busy ? "disabled" : ""}>
                    ${m.upvotedByMe ? "Add my note" : `▲ ${Number(m.votes || 1)} Upvote`}
                  </button>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `;
  }

  function patchSimilarSlot(isHubView = false) {
    const prefix = isHubView ? "hub" : "drawer";
    const slot = document.getElementById(`fb-similar-slot-${prefix}`);
    if (!slot) return;
    const nextHtml = renderSimilarPreviewHtml(prefix);
    if (slot.dataset.renderedHtml !== nextHtml) {
      slot.dataset.renderedHtml = nextHtml;
      slot.innerHTML = nextHtml;
      bindSimilarUpvoteButtons(slot, isHubView);
    }
  }

  // Always-visible, transparent shared context chips with 1-click × removal
  function renderVisibleContextChipsHtml(prefix) {
    const allItems = fbState.contextItems || [];
    const activeItems = allItems.filter((i) => i.included);
    const removedCount = allItems.length - activeItems.length;

    if (allItems.length === 0) return "";

    return `
      <div class="fb-ctx-strip" aria-label="Context shared with your note">
        <div class="fb-ctx-strip-head">
          <span class="fb-ctx-strip-label">
            ${
              activeItems.length > 0
                ? "Included context <span class=\"fb-ctx-hint\">(click × to remove)</span>"
                : "No context will be shared"
            }
          </span>
          <div class="fb-ctx-strip-actions">
            ${
              removedCount > 0
                ? `<button type="button" class="fb-ctx-action-link" data-fb-ctx-restore="${prefix}">Restore (${removedCount})</button>`
                : ""
            }
            ${
              activeItems.length > 1
                ? `<button type="button" class="fb-ctx-action-link" data-fb-ctx-clear="${prefix}">Remove all</button>`
                : ""
            }
          </div>
        </div>
        ${
          activeItems.length > 0
            ? `<div class="fb-ctx-pills">
                 ${activeItems
                   .map(
                     (it) => `
                   <span class="fb-ctx-pill" title="${esc(it.detailText)}">
                     <span class="fb-ctx-pill-icon" aria-hidden="true">${it.icon}</span>
                     <span class="fb-ctx-pill-text">${esc(it.chipText)}</span>
                     <button
                       type="button"
                       class="fb-ctx-pill-kill"
                       data-fb-ctx-kill="${esc(it.key)}"
                       data-fb-prefix="${prefix}"
                       aria-label="Remove ${esc(it.label)} from shared context"
                       title="Remove ${esc(it.label)}"
                     >×</button>
                   </span>
                 `
                   )
                   .join("")}
               </div>`
            : ""
        }
      </div>
    `;
  }

  function renderResultCardHtml(prefix, isDrawer) {
    const r = fbState.result;
    if (!r) return "";
    const issue = r.issue || {};
    const isUpvoted = r.action === "upvoted" || r.action === "already_upvoted" || r.action === "note_added";

    return `
      <div class="fb-result-card ${isUpvoted ? "is-upvote" : "is-created"}">
        <div class="fb-result-icon" aria-hidden="true">${isUpvoted ? "👍" : "✓"}</div>
        <h3 class="fb-result-title">
          ${
            r.autoUpvoted
              ? "Similar request already open — upvoted!"
              : r.action === "note_added"
              ? "Note added — thank you!"
              : isUpvoted
              ? "Vote added — thank you!"
              : "Thanks for helping me improve!"
          }
        </h3>
        <p class="fb-result-sub">${esc(r.message || "")}</p>

        <div class="fb-result-issue">
          <div class="fb-result-issue-top">
            <span class="fb-kind-dot ${issue.kind === "bug" ? "is-bug" : "is-feature"}">${issue.kind === "bug" ? "Bug" : "Idea"}</span>
            ${issue.game ? `<span class="fb-game-chip">${esc(issue.game)}</span>` : ""}
            <span class="fb-vote-pill-static">▲ ${Number(issue.votes || 1)}</span>
          </div>
          <div class="fb-result-issue-title">${esc(issue.title || "")}</div>
        </div>

        <div class="fb-result-actions">
          ${
            isDrawer
              ? `<button type="button" class="btn btn-teal btn-sm" data-fb-close-drawer="true">Back to Game</button>`
              : `<button type="button" class="btn btn-teal btn-sm" data-fb-reset-form="${prefix}">Send another</button>`
          }
          ${
            isDrawer
              ? `<button type="button" class="btn btn-ghost btn-sm" data-fb-reset-form="${prefix}">Send another</button>`
              : ""
          }
        </div>

        ${
          r.autoUpvoted && fbState.lastSubmittedPayload
            ? `<button type="button" class="fb-link-subtle" data-fb-force-new="${prefix}">Different issue? Submit as a separate request →</button>`
            : ""
        }
      </div>
    `;
  }

  function renderReportFormHtml(prefix, isHubView = false) {
    if (fbState.result) {
      return renderResultCardHtml(prefix, !isHubView);
    }

    const isBug = fbState.kind === "bug";

    return `
      <form id="fb-form-${prefix}" class="fb-form fb-form-minimal">
        <div class="fb-seg" role="tablist" aria-label="Feedback type">
          <button type="button" class="fb-seg-btn ${!isBug ? "active is-feature" : ""}" data-fb-kind="feature" data-fb-prefix="${prefix}" role="tab" aria-selected="${!isBug}">
            ✨ Feature / Idea
          </button>
          <button type="button" class="fb-seg-btn ${isBug ? "active is-bug" : ""}" data-fb-kind="bug" data-fb-prefix="${prefix}" role="tab" aria-selected="${isBug}">
            🐞 Bug
          </button>
        </div>

        <div class="fb-field">
          <textarea
            id="fb-msg-${prefix}"
            class="text-input fb-single-input"
            rows="${isHubView ? 4 : 3}"
            maxlength="1200"
            required
            placeholder="${
              isBug
                ? "What broke or felt off? (One quick sentence is plenty)"
                : "What would make this game or site better?"
            }"
          >${esc(fbState.message)}</textarea>
          <div id="fb-similar-slot-${prefix}">${renderSimilarPreviewHtml(prefix)}</div>
        </div>

        ${renderVisibleContextChipsHtml(prefix)}

        <input
          id="fb-hp-${prefix}"
          name="website"
          type="text"
          tabindex="-1"
          autocomplete="off"
          aria-hidden="true"
          style="position:absolute;left:-9999px;width:1px;height:1px;opacity:0;pointer-events:none;"
        />

        <div class="fb-submit-row">
          <button id="fb-submit-btn-${prefix}" type="submit" class="btn btn-gold fb-submit-btn" ${fbState.submitting ? "disabled" : ""}>
            ${
              fbState.submitting
                ? "Sending…"
                : isBug
                ? "Send Bug"
                : "Send Idea"
            }
          </button>
        </div>
      </form>
    `;
  }

  function getFilteredIssues() {
    let list = [...(fbState.issues || [])];
    if (fbState.browseFilter === "bug") {
      list = list.filter((i) => i.kind === "bug");
    } else if (fbState.browseFilter === "feature") {
      list = list.filter((i) => i.kind !== "bug");
    }

    const q = fbState.browseQuery.trim().toLowerCase();
    if (q) {
      list = list.filter((i) => {
        const hay = `${i.title || ""} ${i.summary || ""} ${i.game || ""}`.toLowerCase();
        return hay.includes(q);
      });
    }

    if (fbState.browseSort === "newest") {
      list.sort((a, b) => String(b.createdAt || "").localeCompare(String(a.createdAt || "")));
    } else {
      list.sort(
        (a, b) =>
          Number(b.votes || 1) - Number(a.votes || 1) ||
          String(b.updatedAt || "").localeCompare(String(a.updatedAt || ""))
      );
    }
    return list;
  }

  function renderIssuesListHtml(prefix) {
    const filtered = getFilteredIssues();
    const featCount = fbState.issues.filter((i) => i.kind !== "bug").length;
    const bugCount = fbState.issues.filter((i) => i.kind === "bug").length;

    return `
      <div class="fb-board">
        <div class="fb-board-controls">
          <div class="fb-filter-pills">
            <button type="button" class="fb-pill-filter ${fbState.browseFilter === "all" ? "active" : ""}" data-fb-filter="all" data-fb-prefix="${prefix}">All (${fbState.issues.length})</button>
            <button type="button" class="fb-pill-filter ${fbState.browseFilter === "feature" ? "active" : ""}" data-fb-filter="feature" data-fb-prefix="${prefix}">✨ Ideas (${featCount})</button>
            <button type="button" class="fb-pill-filter ${fbState.browseFilter === "bug" ? "active" : ""}" data-fb-filter="bug" data-fb-prefix="${prefix}">🐞 Bugs (${bugCount})</button>
          </div>
          <div class="fb-board-search-row">
            <input
              type="search"
              class="text-input fb-search-input"
              id="fb-search-${prefix}"
              placeholder="Search open requests…"
              value="${esc(fbState.browseQuery)}"
            />
            <select class="text-input fb-sort-select" id="fb-sort-${prefix}" aria-label="Sort requests">
              <option value="votes" ${fbState.browseSort === "votes" ? "selected" : ""}>Top voted</option>
              <option value="newest" ${fbState.browseSort === "newest" ? "selected" : ""}>Newest</option>
            </select>
            <button type="button" class="icon-btn fb-refresh-btn" data-fb-refresh="${prefix}" title="Refresh" aria-label="Refresh">↻</button>
          </div>
        </div>

        ${
          fbState.issuesLoading && !fbState.issuesLoaded
            ? `<div class="fb-empty">Loading open requests…</div>`
            : filtered.length === 0
            ? `<div class="fb-empty">
                 <div class="fb-empty-icon">💬</div>
                 <strong>No matching requests yet</strong>
                 <p>${
                   fbState.browseQuery || fbState.browseFilter !== "all"
                     ? "Try clearing your filter, or send yours as a new one."
                     : "Be the first to suggest a new game, feature, or bug fix!"
                 }</p>
               </div>`
            : `<div class="fb-issue-list">
                 ${filtered
                   .map((issue) => {
                     const busy = fbState.upvotingIds.has(issue.id);
                     const voted = Boolean(issue.upvotedByMe);
                     return `
                       <article class="fb-issue-card">
                         <button
                           type="button"
                           class="fb-upvote-col ${voted ? "is-voted" : ""}"
                           data-fb-upvote="${esc(issue.id)}"
                           data-fb-prefix="${prefix}"
                           title="${voted ? "You upvoted this" : "Upvote this request"}"
                           ${busy ? "disabled" : ""}
                         >
                           <span class="fb-upvote-arrow" aria-hidden="true">▲</span>
                           <span class="fb-upvote-num">${Number(issue.votes || 1)}</span>
                         </button>
                         <div class="fb-issue-body">
                           <div class="fb-issue-top">
                             <span class="fb-kind-dot ${issue.kind === "bug" ? "is-bug" : "is-feature"}">${issue.kind === "bug" ? "Bug" : "Idea"}</span>
                             ${issue.game ? `<span class="fb-game-chip">${esc(issue.game)}</span>` : ""}
                             ${issue.createdAt ? `<span class="fb-issue-age">${esc(relativeTime(issue.createdAt))}</span>` : ""}
                           </div>
                           <div class="fb-issue-title-plain">${esc(issue.title)}</div>
                           ${issue.summary ? `<p class="fb-issue-summary">${esc(issue.summary)}</p>` : ""}
                         </div>
                       </article>
                     `;
                   })
                   .join("")}
               </div>`
        }
      </div>
    `;
  }

  // --- Surface 1: Seamless In-Game Drawer (1 clean focused view) ---
  function renderDrawer() {
    const root = document.getElementById("feedback-drawer-root");
    if (!root) return;
    if (!fbState.drawerOpen) {
      root.innerHTML = "";
      return;
    }

    const activeEl = document.activeElement;
    const focusId = activeEl && root.contains(activeEl) ? activeEl.id : null;
    const selStart = focusId && typeof activeEl.selectionStart === "number" ? activeEl.selectionStart : null;

    root.innerHTML = `
      <div class="fb-drawer-wrap" role="dialog" aria-modal="true" aria-labelledby="fb-drawer-title">
        <div class="fb-drawer-backdrop" data-fb-close-drawer="true"></div>
        <aside class="fb-drawer-sheet">
          <div class="fb-drawer-handle" aria-hidden="true"></div>
          <div class="fb-drawer-header">
            <div>
              <h2 id="fb-drawer-title">Help Me Improve</h2>
              <div class="fb-drawer-sub">Type an idea or bug · Your game stays live</div>
            </div>
            <button type="button" class="icon-btn" data-fb-close-drawer="true" aria-label="Close">✕</button>
          </div>

          ${
            fbState.liveGameNotice
              ? `<button type="button" class="fb-live-notice" data-fb-close-drawer="true">
                   <span class="fb-live-dot" aria-hidden="true"></span>
                   <span>${esc(fbState.liveGameNotice)} — tap to jump back</span>
                 </button>`
              : ""
          }

          <div class="fb-drawer-scroll">
            ${renderReportFormHtml("drawer", false)}
          </div>

          <div class="fb-drawer-footer">
            <a href="/feedback" target="_blank" rel="noopener noreferrer" class="fb-footer-link">
              Curious? View all open requests in new tab ↗
            </a>
          </div>
        </aside>
      </div>
    `;

    bindCommonEvents(root, "drawer", false);

    if (focusId) {
      const next = document.getElementById(focusId);
      if (next) {
        next.focus();
        if (selStart !== null && typeof next.setSelectionRange === "function") {
          try { next.setSelectionRange(selStart, selStart); } catch {}
        }
      }
    }
  }

  // --- Surface 2: Full "Help Me Improve" Hub View (/feedback) ---
  function renderFullView() {
    refreshContextSnapshot();
    const featCount = fbState.issues.filter((i) => i.kind !== "bug").length;
    const bugCount = fbState.issues.filter((i) => i.kind === "bug").length;
    const totalVotes = fbState.issues.reduce((sum, i) => sum + Number(i.votes || 1), 0);

    return `
      <section class="fb-hub-view" id="fb-hub-root">
        <div class="fb-hub-header">
          <div>
            <span class="hero-badge">Community Roadmap</span>
            <h1>Help Me Improve</h1>
            <p class="fb-hub-sub">
              Got an idea for a game, or found a bug? Write a short note and send it.
            </p>
          </div>
          <div class="fb-hub-header-right">
            <div class="fb-hub-stats">
              <div class="fb-stat"><strong>${featCount}</strong><span>Ideas</span></div>
              <div class="fb-stat"><strong>${bugCount}</strong><span>Bugs</span></div>
              <div class="fb-stat"><strong>${totalVotes}</strong><span>Votes</span></div>
            </div>
          </div>
        </div>

        <div class="fb-hub-grid">
          <div class="fb-hub-form-col">
            <div class="panel-card fb-hub-card">
              <div class="fb-card-head">
                <h2>Share an Idea or Bug</h2>
              </div>
              ${renderReportFormHtml("hub", true)}
            </div>
          </div>

          <div class="fb-hub-board-col">
            <div class="panel-card fb-hub-card">
              <div class="fb-card-head">
                <h2>Open Requests</h2>
                <span class="fb-board-hint">Tap ▲ to vote up</span>
              </div>
              ${renderIssuesListHtml("hub")}
            </div>
          </div>
        </div>
      </section>
    `;
  }

  function mountFullView() {
    const root = document.getElementById("fb-hub-root");
    if (!root) return;
    bindCommonEvents(root, "hub", true);
    if (!fbState.issuesLoaded && !fbState.issuesLoading) {
      loadOpenIssues(false);
    }
  }

  function refreshVisibleSurfaces(preserveFocus = true) {
    if (fbState.drawerOpen) {
      renderDrawer();
    }
    const hubRoot = document.getElementById("fb-hub-root");
    if (hubRoot) {
      const activeEl = preserveFocus ? document.activeElement : null;
      const focusId = activeEl && hubRoot.contains(activeEl) ? activeEl.id : null;
      const selStart = focusId && typeof activeEl.selectionStart === "number" ? activeEl.selectionStart : null;
      hubRoot.outerHTML = renderFullView();
      const nextRoot = document.getElementById("fb-hub-root");
      if (nextRoot) bindCommonEvents(nextRoot, "hub", true);
      if (focusId) {
        const next = document.getElementById(focusId);
        if (next) {
          next.focus();
          if (selStart !== null && typeof next.setSelectionRange === "function") {
            try { next.setSelectionRange(selStart, selStart); } catch {}
          }
        }
      }
    }
  }

  async function handleUpvote(issueId, isHubView = false, fromSimilar = false) {
    if (!issueId || fbState.upvotingIds.has(issueId)) return;
    fbState.upvotingIds.add(issueId);
    refreshVisibleSurfaces(false);

    const note = fromSimilar ? fbState.message.trim() : "";
    try {
      const payload = {
        issueId,
        clientId: getClientId(),
        details: note,
        context: fromSimilar ? collectSelectedContext() : undefined,
      };
      const { ok, data } = await apiJson("/api/feedback/upvote", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (!ok) {
        showToast(data.error || "Could not add upvote right now.", true);
      } else {
        const updated = data.issue;
        if (updated) {
          const idx = fbState.issues.findIndex((i) => i.id === updated.id);
          if (idx >= 0) fbState.issues[idx] = { ...fbState.issues[idx], ...updated };
          fbState.similarMatches = fbState.similarMatches.map((m) =>
            m.id === updated.id ? { ...m, votes: updated.votes, upvotedByMe: true } : m
          );
        }
        if (note && !data.noteSaved) {
          // Only the vote counted. The note stays in the box, so it can still be sent.
          showToast("You voted, but your note was not saved. Try again in a minute, or send it as a new request.", true);
          return;
        }
        if (fromSimilar) {
          fbState.result = {
            action: data.action || "upvoted",
            autoUpvoted: false,
            issue: updated,
            message: data.message || "Added your upvote!",
          };
          fbState.message = "";
          fbState.similarMatches = [];
        }
        showToast(data.message || "Upvoted!");
      }
    } catch {
      showToast("Connection hiccup — could not upvote.", true);
    } finally {
      fbState.upvotingIds.delete(issueId);
      refreshVisibleSurfaces(false);
    }
  }

  async function handleSubmit(isHubView = false, forceNew = false) {
    if (fbState.submitting) return;
    const prefix = isHubView ? "hub" : "drawer";
    const hpVal = (document.getElementById(`fb-hp-${prefix}`)?.value || "").trim();
    const { title, details } = splitMessageIntoTitleAndDetails(fbState.message);

    const payload = forceNew && fbState.lastSubmittedPayload
      ? { ...fbState.lastSubmittedPayload, forceNew: true }
      : {
          kind: fbState.kind,
          title,
          details,
          clientId: getClientId(),
          context: collectSelectedContext(),
          // The player has seen the match and still presses Send: it is a new request.
          forceNew: fbState.askedAbout === fbState.message || fbState.similarMatches.some((m) => m.autoMatch),
          askFirst: true,
          website: hpVal,
        };

    if (!payload.title || payload.title.length < 6) {
      showToast("Write a few words describing the idea or bug (at least 6 characters).", true);
      return;
    }

    fbState.submitting = true;
    fbState.lastSubmittedPayload = payload;
    refreshVisibleSurfaces(false);

    try {
      const { ok, data } = await apiJson("/api/feedback/submit", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (!ok) {
        showToast(data.error || "Could not submit right now.", true);
      } else if (data.action === "similar_found" && data.match) {
        fbState.askedAbout = fbState.message;
        fbState.similarMatches = [data.match];
        showToast("Not sent yet. Is it the same as the open request shown?");
      } else {
        fbState.result = data;
        if (data.issue) {
          const idx = fbState.issues.findIndex((i) => i.id === data.issue.id);
          if (idx >= 0) fbState.issues[idx] = { ...fbState.issues[idx], ...data.issue };
          else fbState.issues.unshift(data.issue);
          updateOpenCountBadge();
        }
        fbState.message = "";
        fbState.similarMatches = [];
        showToast(data.autoUpvoted ? "Upvoted existing similar request!" : "Sent — thanks for helping!");
      }
    } catch {
      showToast("Connection hiccup — please try again.", true);
    } finally {
      fbState.submitting = false;
      refreshVisibleSurfaces(false);
    }
  }

  function bindSimilarUpvoteButtons(container, isHubView) {
    container.querySelectorAll("[data-fb-similar-upvote]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleUpvote(btn.dataset.fbSimilarUpvote, isHubView, true);
      });
    });
  }

  function bindCommonEvents(root, prefix, isHubView) {
    root.querySelectorAll("[data-fb-close-drawer]").forEach((el) => {
      el.addEventListener("click", () => closeDrawer());
    });

    root.querySelectorAll("[data-fb-kind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextKind = btn.dataset.fbKind === "bug" ? "bug" : "feature";
        if (fbState.kind !== nextKind) {
          fbState.kind = nextKind;
          refreshVisibleSurfaces(false);
          if (fbState.message.trim().length >= 3) scheduleSimilarCheck(isHubView);
        }
      });
    });

    const msgEl = document.getElementById(`fb-msg-${prefix}`);
    if (msgEl) {
      msgEl.addEventListener("input", () => {
        fbState.message = msgEl.value;
        scheduleSimilarCheck(isHubView);
      });
    }

    root.querySelectorAll("[data-fb-ctx-kill]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = fbState.contextItems.find((i) => i.key === btn.dataset.fbCtxKill);
        if (item) {
          item.included = false;
          refreshVisibleSurfaces(false);
          if (item.key === "game" && fbState.message.trim().length >= 3) {
            scheduleSimilarCheck(isHubView);
          }
        }
      });
    });

    root.querySelectorAll("[data-fb-ctx-restore]").forEach((btn) => {
      btn.addEventListener("click", () => {
        for (const it of fbState.contextItems) it.included = true;
        refreshVisibleSurfaces(false);
      });
    });

    root.querySelectorAll("[data-fb-ctx-clear]").forEach((btn) => {
      btn.addEventListener("click", () => {
        for (const it of fbState.contextItems) it.included = false;
        refreshVisibleSurfaces(false);
      });
    });

    const form = document.getElementById(`fb-form-${prefix}`);
    if (form) {
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        handleSubmit(isHubView, false);
      });
    }

    root.querySelectorAll("[data-fb-reset-form]").forEach((btn) => {
      btn.addEventListener("click", () => {
        fbState.result = null;
        fbState.lastSubmittedPayload = null;
        fbState.similarMatches = [];
        refreshVisibleSurfaces(false);
      });
    });

    root.querySelectorAll("[data-fb-force-new]").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleSubmit(isHubView, true);
      });
    });

    bindSimilarUpvoteButtons(root, isHubView);

    // Browse controls (/feedback)
    root.querySelectorAll("[data-fb-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        fbState.browseFilter = btn.dataset.fbFilter || "all";
        refreshVisibleSurfaces(false);
      });
    });

    const searchEl = document.getElementById(`fb-search-${prefix}`);
    if (searchEl) {
      searchEl.addEventListener("input", () => {
        fbState.browseQuery = searchEl.value;
        refreshVisibleSurfaces(true);
      });
    }

    const sortEl = document.getElementById(`fb-sort-${prefix}`);
    if (sortEl) {
      sortEl.addEventListener("change", () => {
        fbState.browseSort = sortEl.value || "votes";
        refreshVisibleSurfaces(false);
      });
    }

    root.querySelectorAll("[data-fb-refresh]").forEach((btn) => {
      btn.addEventListener("click", () => loadOpenIssues(true));
    });

    root.querySelectorAll("[data-fb-upvote]").forEach((btn) => {
      btn.addEventListener("click", () => handleUpvote(btn.dataset.fbUpvote, isHubView, false));
    });
  }

  function openDrawer(opts = {}) {
    refreshContextSnapshot();
    const rawCtx = typeof window.ChaiContextProvider === "function" ? window.ChaiContextProvider() : {};
    const hasErrors = Array.isArray(rawCtx.recentErrors) && rawCtx.recentErrors.length > 0;
    if (opts.kind === "bug" || opts.kind === "feature") {
      fbState.kind = opts.kind;
    } else if (!fbState.message) {
      fbState.kind = hasErrors ? "bug" : "feature";
    }
    fbState.result = null;
    fbState.liveGameNotice = "";
    fbState.drawerOpen = true;
    renderDrawer();
    if (!fbState.issuesLoaded && !fbState.issuesLoading) {
      loadOpenIssues(false);
    }
    setTimeout(() => {
      document.getElementById("fb-msg-drawer")?.focus();
    }, 60);
  }

  function closeDrawer() {
    if (!fbState.drawerOpen) return;
    fbState.drawerOpen = false;
    fbState.liveGameNotice = "";
    renderDrawer();
  }

  function notifyGameUpdate(label) {
    if (!fbState.drawerOpen) return;
    fbState.liveGameNotice = String(label || "Game updated");
    const existing = document.querySelector("#feedback-drawer-root .fb-live-notice span:last-child");
    if (existing) {
      existing.textContent = `${fbState.liveGameNotice} — tap to jump back`;
    } else {
      renderDrawer();
    }
  }

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && fbState.drawerOpen) {
      closeDrawer();
    }
  });

  window.ChaiFeedback = {
    openDrawer,
    closeDrawer,
    isDrawerOpen: () => fbState.drawerOpen,
    notifyGameUpdate,
    renderFullView,
    mountFullView,
    loadOpenIssues,
    setKind: (k) => {
      fbState.kind = k === "bug" ? "bug" : "feature";
      fbState.result = null;
    },
  };
})();
