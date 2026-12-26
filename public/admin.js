(() => {
  "use strict";

  const adminState = {
    loading: false,
    busyKey: "",
    token: "",
    config: null,
    data: null,
    error: "",
    metric: "players", // players | rooms | rounds
    rangeDays: 14, // 14 | 30
    growthRange: 30, // 7 | 30
    activeTab: "", // "analytics" | "releases" (driven by top-level menu)
    pipelineFilter: "all", // all | publish | staging | pr | prioritized
    newKindFilter: "all", // all | bug | feature
    olderKindFilter: "all", // all | bug | feature
    olderExpanded: false,
    doneExpanded: false,
    sortBy: "rank", // rank | plays | p7 | r7 | rd7 | p30 | pop | live
    sortDir: "asc",
    autoRefresh: true,
    refreshTimer: null,
    gsiLoading: false,
    mounted: false,
    rejectPr: null, // { prNumber, issueNumber, title, branch }
    rejectFeedback: "",
    rejectError: "",
    releaseRejectModal: null, // { selectedPrs: number[], feedback: string, error: string }
  };

  let adminToastTimer = null;
  function showAdminToast(message, isError = false) {
    const el = document.getElementById("toast");
    if (!el || !message) return;
    el.textContent = message;
    el.classList.remove("hidden", "toast-error");
    if (isError) el.classList.add("toast-error");
    clearTimeout(adminToastTimer);
    adminToastTimer = setTimeout(() => {
      el.classList.add("hidden");
    }, 3200);
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(n) {
    return Number(n || 0).toLocaleString();
  }

  function fmtUptime(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d > 0) return `${d}d ${h}h`;
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m}m ${s % 60}s`;
    return `${s}s`;
  }

  function fmtIdle(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    if (s < 10) return "just now";
    if (s < 60) return `${s}s ago`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ago`;
    return `${Math.floor(m / 60)}h ${m % 60}m ago`;
  }

  function fmtShortDate(iso) {
    if (!iso) return "";
    const parts = String(iso).split("-");
    if (parts.length !== 3) return iso;
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const m = months[Number(parts[1]) - 1] || parts[1];
    return `${m} ${Number(parts[2])}`;
  }

  function fmtDoneDate(iso) {
    if (!iso) return "";
    const ts = Date.parse(iso);
    if (!Number.isFinite(ts)) return "";
    const diffSec = Math.floor((Date.now() - ts) / 1000);
    if (diffSec >= 0 && diffSec < 3600) {
      return `${Math.max(1, Math.floor(diffSec / 60))}m ago`;
    }
    if (diffSec >= 0 && diffSec < 86400) {
      return `${Math.floor(diffSec / 3600)}h ago`;
    }
    const d = new Date(ts);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return `${months[d.getMonth()]} ${d.getDate()}`;
  }

  async function apiJson(url, opts = {}) {
    const authHeaders = adminState.token ? { Authorization: `Bearer ${adminState.token}` } : {};
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...authHeaders, ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  function stopAutoRefresh() {
    if (adminState.refreshTimer) {
      clearInterval(adminState.refreshTimer);
      adminState.refreshTimer = null;
    }
  }

  function syncAutoRefresh() {
    stopAutoRefresh();
    if (!adminState.mounted || !adminState.autoRefresh || !adminState.config?.authenticated) return;
    const intervalMs = adminState.activeTab === "releases" ? 60000 : 10000;
    adminState.refreshTimer = setInterval(() => {
      if (
        adminState.mounted &&
        adminState.config?.authenticated &&
        !adminState.busyKey &&
        !adminState.rejectPr &&
        !adminState.releaseRejectModal &&
        document.visibilityState !== "hidden"
      ) {
        fetchOverview({ silent: true });
      }
    }, intervalMs);
  }

  function repaint() {
    if (!adminState.mounted) return;
    const container = document.getElementById("admin-analytics-root");
    if (!container) return;
    container.innerHTML = renderInner();
    bindInnerEvents();
    if (!adminState.loading && !adminState.config?.authenticated && adminState.config?.googleEnabled) {
      initGoogleSignInButton();
    }
  }

  function loadGoogleScript() {
    if (window.google?.accounts?.id) return Promise.resolve();
    if (adminState.gsiLoading) {
      return new Promise((resolve) => {
        const iv = setInterval(() => {
          if (window.google?.accounts?.id) {
            clearInterval(iv);
            resolve();
          }
        }, 120);
        setTimeout(() => {
          clearInterval(iv);
          resolve();
        }, 5000);
      });
    }
    adminState.gsiLoading = true;
    return new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "https://accounts.google.com/gsi/client";
      s.async = true;
      s.defer = true;
      s.onload = () => {
        adminState.gsiLoading = false;
        resolve();
      };
      s.onerror = () => {
        adminState.gsiLoading = false;
        resolve();
      };
      document.head.appendChild(s);
    });
  }

  async function initGoogleSignInButton() {
    const clientId = adminState.config?.googleClientId;
    if (!clientId) return;
    await loadGoogleScript();
    const mount = document.getElementById("admin-google-btn");
    if (!mount || !window.google?.accounts?.id) return;
    mount.innerHTML = "";
    window.google.accounts.id.initialize({
      client_id: clientId,
      callback: async (resp) => {
        if (!resp?.credential) return;
        adminState.error = "";
        adminState.loading = true;
        repaint();
        try {
          const r = await apiJson("/api/analytics/login", {
            method: "POST",
            body: JSON.stringify({ idToken: resp.credential }),
          });
          adminState.loading = false;
          if (!r.ok) {
            adminState.error = r.data?.error || "Google sign-in failed.";
            repaint();
            return;
          }
          adminState.token = r.data?.token || "";
          adminState.config = { ...(adminState.config || {}), authenticated: true, user: r.data.user };
          window.ChaiAdminOnAuthChange?.(true);
          if (r.data?.overview) {
            adminState.data = r.data.overview;
            repaint();
          } else {
            await fetchOverview();
          }
          syncAutoRefresh();
        } catch {
          adminState.loading = false;
          adminState.error = "Sign-in request failed. Please try again.";
          repaint();
        }
      },
    });
    window.google.accounts.id.renderButton(mount, {
      theme: "outline",
      size: "large",
      width: 280,
      text: "signin_with",
    });
  }

  async function fetchConfig() {
    adminState.loading = true;
    adminState.error = "";
    repaint();
    const res = await apiJson("/api/analytics/config");
    adminState.loading = false;
    if (!res.ok) {
      adminState.error = res.data?.error || "Unable to load admin settings.";
      repaint();
      return;
    }
    adminState.config = res.data;
    window.ChaiAdminOnAuthChange?.(Boolean(adminState.config.authenticated));
    if (adminState.config.authenticated) {
      await fetchOverview();
      syncAutoRefresh();
    } else {
      repaint();
    }
  }

  async function fetchOverview({ silent = false, force = false } = {}) {
    if (!silent) {
      adminState.loading = true;
      adminState.error = "";
      repaint();
    }
    const qs = force ? "days=30&refresh=1" : "days=30";
    const res = await apiJson(`/api/analytics/overview?${qs}`);
    adminState.loading = false;
    if (res.status === 401 || res.status === 403) {
      adminState.token = "";
      adminState.config = { ...(adminState.config || {}), authenticated: false, user: null };
      adminState.data = null;
      window.ChaiAdminOnAuthChange?.(false);
      stopAutoRefresh();
      repaint();
      return;
    }
    if (!res.ok) {
      adminState.error = res.data?.error || "Failed to load analytics.";
      repaint();
      return;
    }
    adminState.data = res.data;
    repaint();
    if (force) {
      showAdminToast("Refreshed latest GitHub & Staging status.");
    }
  }

  function renderAuthGate() {
    const cfg = adminState.config || {};
    return `
      <section class="admin-auth-wrap">
        <div class="admin-auth-card">
          <div class="admin-auth-badge">🔒 Owner Only</div>
          <h1>Arcade Admin</h1>
          <p class="admin-auth-sub">This view is restricted to the authenticated arcade owner.</p>
          ${adminState.error ? `<div class="admin-alert-err">${esc(adminState.error)}</div>` : ""}

          ${
            adminState.loading
              ? `<div class="admin-loading" style="padding:18px 0;">Signing you in…</div>`
              : cfg.googleEnabled
              ? `<div class="admin-google-wrap"><div id="admin-google-btn"></div></div>`
              : ""
          }

          ${
            cfg.googleEnabled && cfg.passcodeEnabled
              ? `<div class="admin-divider">or sign in with Owner Passcode${cfg.isStaging ? " (Staging)" : ""}</div>`
              : ""
          }

          ${
            cfg.passcodeEnabled
              ? `<form id="admin-code-form" class="admin-code-form">
                   <label class="field-label" for="admin-passcode">Owner Passcode</label>
                   <input id="admin-passcode" class="text-input" type="password" placeholder="Enter owner passcode" autocomplete="current-password" required />
                   <button type="submit" class="btn btn-gold" ${adminState.loading ? "disabled" : ""}>
                     ${adminState.loading ? "Signing in..." : "Sign In"}
                   </button>
                 </form>`
              : ""
          }

          ${
            !cfg.googleEnabled && !cfg.passcodeEnabled
              ? `<div class="admin-alert-err">Owner authentication is not configured on this server (set <code>GOOGLE_CLIENT_ID</code> or <code>ADMIN_INVITE_CODE</code>).</div>`
              : ""
          }
        </div>
      </section>
    `;
  }

  function sortGames(games) {
    const list = [...(games || [])];
    const dir = adminState.sortDir === "asc" ? 1 : -1;
    const valOf = (g) => {
      switch (adminState.sortBy) {
        case "plays":
          return g.plays || 0;
        case "p7":
          return g.last7d?.players || 0;
        case "r7":
          return g.last7d?.rooms || 0;
        case "rd7":
          return g.last7d?.rounds || 0;
        case "p30":
          return g.last30d?.players || 0;
        case "pop":
          return g.popularityScore || 0;
        case "live":
          return (g.livePlayers || 0) * 100 + (g.liveRooms || 0);
        case "rank":
        default:
          return g.rank != null ? g.rank : 9999;
      }
    };
    list.sort((a, b) => {
      const diff = valOf(a) - valOf(b);
      if (diff !== 0) return diff * dir;
      return String(a.title || "").localeCompare(String(b.title || ""));
    });
    return list;
  }

  function fmtPct(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return `${Number(val).toFixed(1)}%`;
  }

  function renderGrowthFunnelPanel(growth) {
    const g = growth || {};
    const is7d = adminState.growthRange === 7;
    const totals = (is7d ? g.last7d : g.last30d) || {};
    const rates = (is7d ? g.rates7d : g.rates30d) || {};
    const badges = Array.isArray(is7d ? g.healthBadges7d : g.healthBadges30d)
      ? (is7d ? g.healthBadges7d : g.healthBadges30d)
      : [];
    const attrRows = Array.isArray(is7d ? g.attribution7d : g.attribution30d)
      ? (is7d ? g.attribution7d : g.attribution30d)
      : [];

    const visits = Number(totals.visits || 0);
    const rooms = Number(totals.roomsCreated || 0);
    const activated = Number(totals.activatedRooms || 0);
    const completed = Number(totals.completedGames || 0);
    const replays = Number(totals.replays || 0);
    const shares = Number(totals.shareClicks || 0);
    const repeatHosts = Number(totals.repeatHosts || 0);

    const statusMeta = (st) => {
      if (st === "go") return { cls: "is-go", icon: "✅", text: "Go" };
      if (st === "watch") return { cls: "is-watch", icon: "⚠️", text: "Watch" };
      if (st === "no-go") return { cls: "is-nogo", icon: "🛑", text: "No-Go" };
      return { cls: "is-pending", icon: "⏳", text: "Collecting" };
    };

    const steps = [
      { label: "Landing", sub: "Unique visits", count: visits, conv: null, convLabel: "" },
      { label: "Room Created", sub: "Host lobbies", count: rooms, conv: rates.visitToRoomPct, convLabel: "of visits" },
      { label: "Activated", sub: "2+ players & 1+ rd", count: activated, conv: rates.roomToActivatedPct, convLabel: "of rooms" },
      { label: "Completed", sub: "Reached finished", count: completed, conv: rates.activatedToCompletedPct, convLabel: "of activated" },
      { label: "Replays", sub: "Play again / switch", count: replays, conv: rates.completedToReplayPct, convLabel: "of completed" },
    ];

    return `
      <div class="admin-panel admin-growth-panel">
        <div class="admin-panel-head">
          <div>
            <h2>Growth &amp; Attribution Funnel</h2>
            <p class="admin-panel-sub">Privacy-safe first-touch UTM/referrer attribution &amp; Go/No-Go conversion gates (${is7d ? "last 7 days" : "last 30 days"}, UTC)</p>
          </div>
          <div class="admin-chart-controls">
            <div class="admin-seg">
              <button class="admin-seg-btn ${is7d ? "active" : ""}" data-growth-range="7">7d</button>
              <button class="admin-seg-btn ${!is7d ? "active" : ""}" data-growth-range="30">30d</button>
            </div>
          </div>
        </div>

        <!-- Go / No-Go Health Badges -->
        <div class="admin-health-badges">
          ${badges
            .map((b) => {
              const sm = statusMeta(b.status);
              return `
                <div class="admin-health-badge ${sm.cls}" title="Target: ${esc(b.targetLabel)} (${fmtNum(b.numerator)} / ${fmtNum(b.denominator)})">
                  <div class="admin-health-badge-top">
                    <span class="admin-health-badge-lbl">${esc(b.label)}</span>
                    <span class="admin-health-pill ${sm.cls}">${sm.icon} ${sm.text}</span>
                  </div>
                  <div class="admin-health-badge-val">${fmtPct(b.valuePct)}</div>
                  <div class="admin-health-badge-sub">${fmtNum(b.numerator)} / ${fmtNum(b.denominator)} · Goal ${esc(b.targetLabel)}</div>
                </div>
              `;
            })
            .join("")}
        </div>

        <!-- 5-Step Conversion Funnel -->
        <div class="admin-funnel-strip">
          ${steps
            .map(
              (st, idx) => `
            ${idx > 0 ? `<div class="admin-funnel-arrow" aria-hidden="true">→</div>` : ""}
            <div class="admin-funnel-step">
              <div class="admin-funnel-step-lbl">${esc(st.label)}</div>
              <div class="admin-funnel-step-val">${fmtNum(st.count)}</div>
              <div class="admin-funnel-step-sub">${esc(st.sub)}</div>
              ${
                st.convLabel
                  ? `<div class="admin-funnel-step-rate"><strong>${fmtPct(st.conv)}</strong> ${esc(st.convLabel)}</div>`
                  : `<div class="admin-funnel-step-rate"><strong>${fmtPct(rates.visitToActivatedPct)}</strong> visit → activated</div>`
              }
            </div>
          `
            )
            .join("")}
        </div>

        <!-- Secondary Growth Signals -->
        <div class="admin-growth-meta-row">
          <div class="admin-growth-stat-chip">
            <span class="admin-muted">Share Clicks</span>
            <strong>${fmtNum(shares)}</strong>
            <span class="admin-muted">(${fmtPct(rates.sharePerRoomPct)} / room)</span>
          </div>
          <div class="admin-growth-stat-chip">
            <span class="admin-muted">Repeat Hosts</span>
            <strong>${fmtNum(repeatHosts)}</strong>
            <span class="admin-muted">(${fmtPct(rates.repeatHostPct)} of rooms)</span>
          </div>
          <div class="admin-growth-stat-chip">
            <span class="admin-muted">Today (UTC)</span>
            <strong>${fmtNum(g.today?.visits)}</strong> visits · <strong>${fmtNum(g.today?.roomsCreated)}</strong> rooms · <strong>${fmtNum(g.today?.activatedRooms)}</strong> activated
          </div>
        </div>

        <!-- UTM / Referrer Attribution Breakdown Table -->
        <div class="admin-growth-subhead">
          <h3>Attribution Breakdown (UTM Source / Campaign / Referrer)</h3>
        </div>
        ${
          attrRows.length === 0
            ? `<div class="admin-empty">No attributed visits or rooms recorded in this window yet.</div>`
            : `<div class="admin-table-wrap">
                 <table class="admin-table">
                   <thead>
                     <tr>
                       <th>Source</th>
                       <th>Medium</th>
                       <th>Campaign</th>
                       <th>Referrer</th>
                       <th>Visits</th>
                       <th>Rooms</th>
                       <th>Activated (2+p)</th>
                       <th>Activation %</th>
                       <th>Completed</th>
                       <th>Replays</th>
                       <th>Shares</th>
                     </tr>
                   </thead>
                   <tbody>
                     ${attrRows
                       .map(
                         (row) => `
                       <tr>
                         <td><strong>${esc(row.utmSource || (row.referrerHost ? "referral" : "direct"))}</strong></td>
                         <td class="admin-muted">${esc(row.utmMedium || "—")}</td>
                         <td>${row.utmCampaign ? `<code class="admin-branch-code">${esc(row.utmCampaign)}</code>` : `<span class="admin-muted">—</span>`}</td>
                         <td class="admin-muted">${esc(row.referrerHost || "—")}</td>
                         <td>${fmtNum(row.visits)}</td>
                         <td>${fmtNum(row.roomsCreated)}</td>
                         <td><strong>${fmtNum(row.activatedRooms)}</strong></td>
                         <td>${fmtPct(row.activationRatePct)}</td>
                         <td>${fmtNum(row.completedGames)}</td>
                         <td>${fmtNum(row.replays)}</td>
                         <td>${fmtNum(row.shareClicks)}</td>
                       </tr>
                     `
                       )
                       .join("")}
                   </tbody>
                 </table>
               </div>`
        }
      </div>
    `;
  }

  function renderTimelineChart(timeline) {
    const slice = (timeline || []).slice(-adminState.rangeDays);
    const metric = adminState.metric;
    const metricLabel = metric === "players" ? "Players" : metric === "rooms" ? "Rooms" : "Rounds";
    const maxVal = Math.max(1, ...slice.map((d) => Number(d[metric] || 0)));
    const totalVal = slice.reduce((acc, d) => acc + Number(d[metric] || 0), 0);

    return `
      <div class="admin-panel">
        <div class="admin-panel-head">
          <div>
            <h2>Daily ${metricLabel} Trend</h2>
            <p class="admin-panel-sub">${fmtNum(totalVal)} total ${metricLabel.toLowerCase()} in the last ${slice.length} days (UTC)</p>
          </div>
          <div class="admin-chart-controls">
            <div class="admin-seg">
              <button class="admin-seg-btn ${metric === "players" ? "active" : ""}" data-admin-metric="players">Players</button>
              <button class="admin-seg-btn ${metric === "rooms" ? "active" : ""}" data-admin-metric="rooms">Rooms</button>
              <button class="admin-seg-btn ${metric === "rounds" ? "active" : ""}" data-admin-metric="rounds">Rounds</button>
            </div>
            <div class="admin-seg">
              <button class="admin-seg-btn ${adminState.rangeDays === 14 ? "active" : ""}" data-admin-range="14">14d</button>
              <button class="admin-seg-btn ${adminState.rangeDays === 30 ? "active" : ""}" data-admin-range="30">30d</button>
            </div>
          </div>
        </div>
        <div class="admin-chart" style="--cols:${slice.length}">
          ${slice
            .map((d, idx) => {
              const val = Number(d[metric] || 0);
              const pct = Math.max(val > 0 ? 6 : 2, Math.round((val / maxVal) * 100));
              const showLabel = slice.length <= 14 || idx % 3 === 0 || idx === slice.length - 1;
              const isToday = idx === slice.length - 1;
              const tip = `${d.date}: ${d.players} players · ${d.rooms} rooms · ${d.rounds} rounds`;
              return `
                <div class="admin-bar-col ${isToday ? "is-today" : ""}" title="${esc(tip)}">
                  <div class="admin-bar-val">${val > 0 ? fmtNum(val) : ""}</div>
                  <div class="admin-bar-track">
                    <div class="admin-bar-fill ${val === 0 ? "is-zero" : ""}" style="height:${pct}%"></div>
                  </div>
                  <div class="admin-bar-lbl">${showLabel ? esc(fmtShortDate(d.date)) : ""}</div>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `;
  }

  function renderDashboard() {
    const d = adminState.data;
    if (!d) {
      return `<div class="admin-loading">Loading analytics...</div>`;
    }
    const h = d.health || {};
    const s = d.summary || {};
    const lim = d.limits || {};
    const dep = d.deployment || {};
    const promo = dep.promotion || {};
    const liveRooms = d.liveRooms || [];
    const games = sortGames(d.games || []);
    const fb = d.feedback || {};
    const maxPlays = Math.max(1, ...games.map((g) => Number(g.plays || 0)));
    const updatedStr = d.generatedAt ? new Date(d.generatedAt).toLocaleTimeString() : "";
    const currentRev = h.revision || "local";
    const gitRef = dep.gitRef || h.gitRef || "";
    const gitSha = dep.gitSha || h.gitSha || "";
    const shortSha = gitSha ? gitSha.slice(0, 7) : "";
    const prNumber = dep.prNumber || h.prNumber || "";
    const stagedPrNumbers = Array.isArray(dep.stagedPrNumbers) ? dep.stagedPrNumbers : [];
    const openPrs = Array.isArray(dep.openPrs) ? dep.openPrs : [];
    const mergedPrs = Array.isArray(dep.mergedPrs) ? dep.mergedPrs : [];
    const openIssues = Array.isArray(fb.issues) ? fb.issues : Array.isArray(fb.recent) ? fb.recent : [];
    const closedIssues = Array.isArray(fb.closedIssues) ? fb.closedIssues : [];
    const approvedPrNumbers = Array.isArray(h.promotionPrNumbers) ? h.promotionPrNumbers : [];
    const prUrl = prNumber ? `https://github.com/sivaedupuganti/chilling-with-chai/pull/${encodeURIComponent(prNumber)}` : "";
    const isPendingProd = Boolean(h.promotionPending) && approvedPrNumbers.length > 0;
    const promoTimeStr = promo.approvedAt ? new Date(promo.approvedAt).toLocaleString() : "";
    const stagingRev = dep.stagingRevision || "";
    const stagedOpenPrs = openPrs.filter((p) => p.onStaging);
    const allStagedApproved =
      stagedOpenPrs.length > 0 && stagedOpenPrs.every((p) => p.approved);
    const approvedSummaryLabel =
      approvedPrNumbers.length > 0
        ? approvedPrNumbers.map((n) => `#${n}`).join(", ")
        : "";

    if (!adminState.activeTab) {
      const hash = (window.location.hash || "").replace(/^#/, "").toLowerCase();
      const qTab = new URLSearchParams(window.location.search).get("tab")?.toLowerCase() || "";
      const path = (window.location.pathname || "").toLowerCase();
      if (
        hash === "releases" ||
        qTab === "releases" ||
        hash === "changes" ||
        qTab === "changes" ||
        path === "/releases" ||
        path === "/issues"
      ) {
        adminState.activeTab = "releases";
      } else {
        adminState.activeTab = "analytics";
      }
      window.ChaiAdminOnTabChange?.(adminState.activeTab);
    }
    const isReleasesTab = adminState.activeTab === "releases";

    const sortIcon = (col) =>
      adminState.sortBy === col ? (adminState.sortDir === "asc" ? " ▲" : " ▼") : "";

    const extractIssueNumberForPr = (pr) => {
      if (Number(pr?.linkedIssueNumber || 0) > 0) return Number(pr.linkedIssueNumber);
      const branchMatch = String(pr?.branch || "").match(/issue[-_/]?(\d+)/i);
      if (branchMatch) return Number(branchMatch[1]);
      const titleMatch = String(pr?.title || "").match(/#(\d+)/);
      if (titleMatch) return Number(titleMatch[1]);
      const summaryMatch = String(pr?.summary || "").match(/(?:fixes|closes|resolves)\s+#(\d+)/i);
      if (summaryMatch) return Number(summaryMatch[1]);
      return 0;
    };

    const prByIssueNum = new Map();
    const matchedPrNums = new Set();
    openPrs.forEach((pr) => {
      const linkedIssue = extractIssueNumberForPr(pr);
      if (linkedIssue > 0 && !prByIssueNum.has(linkedIssue)) {
        prByIssueNum.set(linkedIssue, pr);
      }
    });

    const pipelineRows = [];
    const pendingIssues = [];

    openIssues.forEach((issue) => {
      const num = Number(issue.number || 0);
      const pr = num > 0 ? prByIssueNum.get(num) || null : null;
      if (pr) matchedPrNums.add(Number(pr.number));
      const isPrio = Boolean(issue.isPrioritized || issue.priority);
      if (isPrio || pr) {
        pipelineRows.push({ issue, pr });
      } else {
        pendingIssues.push(issue);
      }
    });

    openPrs.forEach((pr) => {
      if (!matchedPrNums.has(Number(pr.number))) {
        pipelineRows.push({ issue: null, pr });
      }
    });

    const stageOf = (row) => {
      if (row.pr?.approved) return "publish";
      if (row.pr?.onStaging) return "staging";
      if (row.pr) return "pr";
      return "prioritized";
    };

    const stageRank = { publish: 0, staging: 1, pr: 2, prioritized: 3 };
    const priorityRank = (issue) => {
      if (!issue) return 99;
      const p = String(issue.priority || "").toUpperCase();
      if (p === "P0") return 0;
      if (p === "P1") return 1;
      if (issue.isPrioritized || p) return 2;
      return 3;
    };

    pipelineRows.forEach((row) => {
      row.stage = stageOf(row);
    });

    pipelineRows.sort((a, b) => {
      const sDiff = stageRank[a.stage] - stageRank[b.stage];
      if (sDiff !== 0) return sDiff;
      const pDiff = priorityRank(a.issue) - priorityRank(b.issue);
      if (pDiff !== 0) return pDiff;
      const vDiff = Number(b.issue?.votes || 0) - Number(a.issue?.votes || 0);
      if (vDiff !== 0) return vDiff;
      return Number(a.issue?.number || a.pr?.number || 0) - Number(b.issue?.number || b.pr?.number || 0);
    });

    const NEW_ISSUE_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;
    const nowTs = Date.now();
    const newIssues = [];
    const olderIssues = [];

    pendingIssues.forEach((issue) => {
      const createdTs = Date.parse(issue.createdAt || "");
      if (!Number.isFinite(createdTs) || nowTs - createdTs <= NEW_ISSUE_WINDOW_MS) {
        newIssues.push(issue);
      } else {
        olderIssues.push(issue);
      }
    });

    newIssues.sort((a, b) => {
      const cDiff = String(b.createdAt || "").localeCompare(String(a.createdAt || ""));
      if (cDiff !== 0) return cDiff;
      return Number(b.votes || 0) - Number(a.votes || 0);
    });

    olderIssues.sort((a, b) => {
      const vDiff = Number(b.votes || 0) - Number(a.votes || 0);
      if (vDiff !== 0) return vDiff;
      return String(b.updatedAt || "").localeCompare(String(a.updatedAt || ""));
    });

    const stageCounts = {
      all: pipelineRows.length,
      publish: pipelineRows.filter((r) => r.stage === "publish").length,
      staging: pipelineRows.filter((r) => r.stage === "staging").length,
      pr: pipelineRows.filter((r) => r.stage === "pr").length,
      prioritized: pipelineRows.filter((r) => r.stage === "prioritized").length,
    };

    const activeFilter = stageCounts[adminState.pipelineFilter] > 0 || adminState.pipelineFilter === "all"
      ? adminState.pipelineFilter
      : "all";
    const visiblePipelineRows =
      activeFilter === "all" ? pipelineRows : pipelineRows.filter((r) => r.stage === activeFilter);

    const visibleNewIssues =
      adminState.newKindFilter === "all"
        ? newIssues
        : newIssues.filter((i) => i.kind === adminState.newKindFilter);

    const visibleOlderIssues =
      adminState.olderKindFilter === "all"
        ? olderIssues
        : olderIssues.filter((i) => i.kind === adminState.olderKindFilter);

    // Build unified Done list (pair merged PRs with closed issues to avoid duplicates)
    const closedByNum = new Map();
    closedIssues.forEach((ci) => {
      if (Number(ci.number || 0) > 0) closedByNum.set(Number(ci.number), ci);
    });
    const pairedClosedNums = new Set();
    const doneItems = [];

    mergedPrs.forEach((pr) => {
      const linkedNum = extractIssueNumberForPr(pr);
      const linkedIssue = linkedNum > 0 ? closedByNum.get(linkedNum) || null : null;
      if (linkedIssue) pairedClosedNums.add(linkedNum);
      doneItems.push({
        issue: linkedIssue,
        pr,
        title: linkedIssue?.title || pr.title,
        summary: linkedIssue?.summary || pr.summary || "",
        timestamp: pr.mergedAt || linkedIssue?.closedAt || pr.updatedAt || "",
      });
    });

    closedIssues.forEach((ci) => {
      const num = Number(ci.number || 0);
      if (num > 0 && pairedClosedNums.has(num)) return;
      doneItems.push({
        issue: ci,
        pr: null,
        title: ci.title,
        summary: ci.summary || "",
        timestamp: ci.closedAt || ci.updatedAt || "",
      });
    });

    doneItems.sort((a, b) => String(b.timestamp || "").localeCompare(String(a.timestamp || "")));

    const renderTriageRow = (issue) => {
      const num = Number(issue.number || 0);
      const canLabel = Boolean(fb.githubConfigured) && num > 0;
      const ageLabel = fmtDoneDate(issue.createdAt || issue.updatedAt);
      const isRowBusy = adminState.busyKey === `issue-${num}`;
      return `
        <div class="admin-triage-row ${isRowBusy ? "is-busy" : ""}">
          <div class="admin-triage-main">
            <div class="admin-rel-meta">
              ${
                num > 0
                  ? `<a href="${esc(issue.url)}" target="_blank" rel="noopener"><strong>#${esc(num)}</strong> ↗</a>`
                  : `<strong>Local</strong>`
              }
              <span class="admin-fb-kind ${issue.kind === "bug" ? "is-bug" : "is-feat"}">${issue.kind === "bug" ? "🐞 Bug" : "✨ Idea"}</span>
              ${issue.game ? `<span class="admin-meta-chip">${esc(issue.game)}</span>` : ""}
              <span class="admin-muted">👍 ${esc(issue.votes || 1)}${ageLabel ? ` · ${esc(ageLabel)}` : ""}</span>
            </div>
            <div class="admin-rel-title">${esc(issue.title)}</div>
            ${issue.summary ? `<div class="admin-rel-summary">${esc(issue.summary)}</div>` : ""}
          </div>
          <div class="admin-triage-actions">
            ${
              canLabel
                ? isRowBusy
                  ? `<span class="admin-muted">Saving…</span>`
                  : `<button type="button" class="btn btn-ghost btn-xs" data-set-issue-priority="${esc(num)}" data-priority-val="P0">🔥 P0</button>
                     <button type="button" class="btn btn-ghost btn-xs" data-set-issue-priority="${esc(num)}" data-priority-val="P1">⚡ P1</button>
                     <button type="button" class="btn btn-teal btn-xs" data-set-issue-priority="${esc(num)}" data-priority-val="prioritized">Prioritize</button>`
                : num > 0
                ? `<a class="btn btn-ghost btn-xs" href="${esc(issue.url)}" target="_blank" rel="noopener">Prioritize on GitHub ↗</a>`
                : `<span class="admin-muted">Local only</span>`
            }
          </div>
        </div>
      `;
    };

    const renderStageStepper = (stage) => {
      const stepIdx = stage === "publish" ? 4 : stage === "staging" ? 3 : stage === "pr" ? 2 : 1;
      const steps = [
        { idx: 1, label: "Prioritized" },
        { idx: 2, label: "PR" },
        { idx: 3, label: "Staging" },
        { idx: 4, label: "Publish" },
      ];
      return `
        <div class="admin-stepper ${stage === "publish" ? "is-ready-ship" : ""}" aria-label="Release stage: ${esc(steps[stepIdx - 1].label)}">
          ${steps
            .map(
              (st, idx) => `
            ${idx > 0 ? `<span class="admin-step-line ${st.idx <= stepIdx ? "is-filled" : ""}" aria-hidden="true"></span>` : ""}
            <span class="admin-step ${st.idx < stepIdx ? "is-done" : st.idx === stepIdx ? "is-current" : ""}">
              <span class="admin-step-dot"></span>
              <span class="admin-step-lbl">${st.label}</span>
            </span>`
            )
            .join("")}
        </div>
      `;
    };

    const unapprovedStagedCount = stagedOpenPrs.filter((p) => !p.approved).length;
    const isPromoBusy = adminState.busyKey === "promo-bulk";
    const stagingVal = dep.stagingValidation || null;

    const renderValidationBadge = () => {
      if (!stagingVal || stagingVal.status !== "validated") {
        return `<span class="admin-meta-chip" title="Run scripts/validate_gameplay.py against Staging">⏳ Gameplay not validated</span>`;
      }
      const totalG = Number(stagingVal.totalGames || 0);
      const passedG = Array.isArray(stagingVal.passedGames) ? stagingVal.passedGames.length : 0;
      const failedList = Array.isArray(stagingVal.failedGames) ? stagingVal.failedGames : [];
      if (stagingVal.stale) {
        return `<span class="admin-prio-pill is-p1" title="Last validation was for a different Staging commit">⚠️ Validation stale (${passedG}/${totalG})</span>`;
      }
      if (stagingVal.ok) {
        return `<span class="admin-safe-deploy-pill" title="${esc(stagingVal.passed || 0)} multiplayer checks passed across ${totalG} games">✅ ${passedG}/${totalG} Games Verified</span>`;
      }
      return `<span class="admin-prio-pill is-p0" title="Failed games: ${esc(failedList.join(", "))}">❌ ${failedList.length}/${totalG} Failed (${esc(failedList.slice(0, 2).join(", "))}${failedList.length > 2 ? "…" : ""})</span>`;
    };

    const renderReleasesView = () => `
        <!-- Environment Flow Strip: Staging Preview → Hourly Rollout → Production -->
        <div class="admin-env-strip">
          <div class="admin-env-card ${stagedOpenPrs.length > 0 ? "is-active-stage" : ""}">
            <div class="admin-env-head">
              <div class="admin-env-eyebrow">1 · Staging Preview</div>
              ${
                dep.stagingUrl
                  ? `<a class="admin-env-link" href="${esc(dep.stagingUrl)}" target="_blank" rel="noopener">Open Staging ↗</a>`
                  : ""
              }
            </div>
            <div class="admin-env-main">
              ${
                stagedOpenPrs.length > 0
                  ? `<strong>${stagedOpenPrs.length} PR${stagedOpenPrs.length === 1 ? "" : "s"} ready to test</strong>`
                  : dep.stagingReachable === false && !stagingRev
                  ? `<span class="admin-prio-pill is-p1">Staging unreachable</span>`
                  : `<span class="admin-meta-chip">No pending PRs</span>`
              }
            </div>
            <div class="admin-env-validation-row">
              ${renderValidationBadge()}
              ${
                stagedOpenPrs.length > 0 && fb.githubConfigured
                  ? `<button type="button" class="btn btn-xs admin-btn-reject" data-open-release-reject="true" ${isPromoBusy ? "disabled" : ""}>Reject PRs…</button>`
                  : ""
              }
            </div>
            <div class="admin-env-sub">
              ${
                stagedOpenPrs.length > 0
                  ? `${stagedOpenPrs
                      .map((p) => `<a href="${esc(p.url)}" target="_blank" rel="noopener">#${esc(p.number)}</a>`)
                      .join(", ")}${stagingRev ? ` · <code>${esc(stagingRev)}</code>` : ""}`
                  : `In sync with Production${stagingRev ? ` · <code>${esc(stagingRev)}</code>` : ""}`
              }
            </div>
          </div>

          <div class="admin-env-arrow" aria-hidden="true">→</div>

          <div class="admin-env-card ${isPendingProd ? "is-queued" : ""}">
            <div class="admin-env-head">
              <div class="admin-env-eyebrow">2 · Hourly Prod Rollout</div>
            </div>
            <div class="admin-env-main">
              ${
                isPendingProd
                  ? `<strong>✅ ${approvedPrNumbers.length} of ${Math.max(approvedPrNumbers.length, stagedOpenPrs.length)} queued</strong>`
                  : stagedOpenPrs.length > 0
                  ? `<strong>0 of ${stagedOpenPrs.length} queued</strong>`
                  : `<span class="admin-muted">No rollout scheduled</span>`
              }
            </div>
            <div class="admin-env-sub admin-env-sub-actions">
              ${
                isPendingProd
                  ? `<span><code>${esc(approvedSummaryLabel)}</code>${promoTimeStr ? ` · ${esc(promoTimeStr)}` : ""}</span>
                     <span class="admin-rel-btn-row">
                       ${
                         unapprovedStagedCount > 0
                           ? `<button type="button" class="btn btn-teal btn-xs" data-admin-publish="true" ${isPromoBusy ? "disabled" : ""}>Approve All (${stagedOpenPrs.length})</button>`
                           : ""
                       }
                       <button type="button" class="btn btn-ghost btn-xs" data-admin-cancel-publish="true" ${isPromoBusy ? "disabled" : ""}>Clear</button>
                     </span>`
                  : stagedOpenPrs.length > 0 && !allStagedApproved
                  ? `<button type="button" class="btn btn-teal btn-xs" data-admin-publish="true" ${isPromoBusy ? "disabled" : ""}>✅ Approve All Staged (${stagedOpenPrs.length})</button>`
                  : `<span>Nothing waiting on Staging.</span>`
              }
            </div>
          </div>

          <div class="admin-env-arrow" aria-hidden="true">→</div>

          <div class="admin-env-card">
            <div class="admin-env-head">
              <div class="admin-env-eyebrow">3 · Production</div>
              <span class="admin-live-pill ${h.draining ? "is-draining" : ""}">
                <span class="admin-live-dot"></span>
                ${h.draining ? "Draining" : "Live"}
              </span>
            </div>
            <div class="admin-env-main">
              ${
                stagedOpenPrs.length === 0
                  ? `<span class="admin-safe-deploy-pill">✓ Up to date with Staging</span>`
                  : `<strong>${stagedOpenPrs.length} staged PR${stagedOpenPrs.length === 1 ? "" : "s"} ahead</strong>`
              }
            </div>
            <div class="admin-env-sub">
              <code>${esc(currentRev)}</code>${shortSha ? ` · <code>${esc(shortSha)}</code>` : ""}
            </div>
          </div>
        </div>

        <!-- Level 1: New Issues (Top of Page for Triage / Prioritization) -->
        <div class="admin-panel ${newIssues.length === 0 ? "admin-panel-compact" : ""}">
          <div class="admin-panel-head">
            <div>
              <h2>New Issues <span class="admin-count-pill ${newIssues.length > 0 ? "is-accent" : ""}">${newIssues.length}</span></h2>
              <p class="admin-panel-sub">${
                newIssues.length > 0
                  ? "Recent unprioritized requests (last 7 days) — prioritize to move into the Release Pipeline."
                  : "All caught up — no new unprioritized issues from the last 7 days."
              }</p>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              ${
                newIssues.length > 3
                  ? `<div class="admin-filter-pills" role="group" aria-label="Filter new issues">
                       <button type="button" class="admin-filter-pill ${adminState.newKindFilter === "all" ? "is-active" : ""}" data-new-filter="all">All (${newIssues.length})</button>
                       <button type="button" class="admin-filter-pill ${adminState.newKindFilter === "bug" ? "is-active" : ""}" data-new-filter="bug">Bugs</button>
                       <button type="button" class="admin-filter-pill ${adminState.newKindFilter === "feature" ? "is-active" : ""}" data-new-filter="feature">Ideas</button>
                     </div>`
                  : ""
              }
              ${
                fb.repoIssuesUrl
                  ? `<a class="btn btn-ghost btn-sm" href="${esc(fb.repoIssuesUrl)}" target="_blank" rel="noopener">GitHub Issues ↗</a>`
                  : ""
              }
            </div>
          </div>
          ${
            newIssues.length > 0
              ? visibleNewIssues.length === 0
                ? `<div class="admin-empty">No new issues match this filter.</div>`
                : `<div class="admin-triage-list">
                     ${visibleNewIssues.map((issue) => renderTriageRow(issue)).join("")}
                   </div>`
              : ""
          }
        </div>

        <!-- Level 2: Consolidated Release Pipeline (Prioritized Issues + PRs + Staging + Publish) -->
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Release Pipeline <span class="admin-count-pill">${pipelineRows.length}</span></h2>
              <p class="admin-panel-sub">Prioritized issues, open PRs, changes on Staging, and PRs approved for the next hourly publish.</p>
            </div>
            ${
              pipelineRows.length > 0
                ? `<div class="admin-filter-pills" role="group" aria-label="Filter pipeline by stage">
                     <button type="button" class="admin-filter-pill ${activeFilter === "all" ? "is-active" : ""}" data-pipeline-filter="all">All (${stageCounts.all})</button>
                     ${stageCounts.publish > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "publish" ? "is-active" : ""}" data-pipeline-filter="publish">Publish (${stageCounts.publish})</button>` : ""}
                     ${stageCounts.staging > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "staging" ? "is-active" : ""}" data-pipeline-filter="staging">Staging (${stageCounts.staging})</button>` : ""}
                     ${stageCounts.pr > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "pr" ? "is-active" : ""}" data-pipeline-filter="pr">PR Open (${stageCounts.pr})</button>` : ""}
                     ${stageCounts.prioritized > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "prioritized" ? "is-active" : ""}" data-pipeline-filter="prioritized">Prioritized (${stageCounts.prioritized})</button>` : ""}
                   </div>`
                : ""
            }
          </div>

          ${
            visiblePipelineRows.length === 0
              ? `<div class="admin-empty">No active items in the release pipeline. Prioritize a new or older issue to queue it for the hourly parallel auto-fixer.</div>`
              : `<div class="admin-table-wrap">
                   <table class="admin-table admin-releases-table">
                     <thead>
                       <tr>
                         <th>Issue / Change</th>
                         <th>Priority</th>
                         <th>Stage &amp; PR</th>
                         <th>Publish</th>
                       </tr>
                     </thead>
                     <tbody>
                       ${visiblePipelineRows
                         .map(({ issue, pr, stage }) => {
                           const num = Number(issue?.number || 0);
                           const prio = String(issue?.priority || "");
                           const isPrio = Boolean(issue?.isPrioritized || prio);
                           const needsRework = Boolean(
                             issue?.needsRework ||
                               (issue?.labels || []).some((l) => String(l).toLowerCase() === "needs-rework")
                           );
                           const canLabel = Boolean(fb.githubConfigured) && num > 0;
                           const canRejectPr = Boolean(fb.githubConfigured) && Boolean(pr);
                           const isIssueBusy = num > 0 && adminState.busyKey === `issue-${num}`;
                           const isPrBusy = pr && adminState.busyKey === `pr-${pr.number}`;

                           const itemCell = issue
                             ? `<div class="admin-rel-meta">
                                  ${
                                    num > 0
                                      ? `<a href="${esc(issue.url)}" target="_blank" rel="noopener"><strong>#${esc(num)}</strong> ↗</a>`
                                      : `<strong>Local</strong>`
                                  }
                                  <span class="admin-fb-kind ${issue.kind === "bug" ? "is-bug" : "is-feat"}">${issue.kind === "bug" ? "🐞 Bug" : "✨ Idea"}</span>
                                  ${needsRework && !pr ? `<span class="admin-prio-pill is-rework">🔁 Rework requested</span>` : ""}
                                  ${issue.game ? `<span class="admin-meta-chip">${esc(issue.game)}</span>` : ""}
                                  <span class="admin-muted">👍 ${esc(issue.votes || 1)}</span>
                                </div>
                                <div class="admin-rel-title">${esc(issue.title)}</div>
                                ${
                                  issue.summary || pr?.summary
                                    ? `<div class="admin-rel-summary">${esc(issue.summary || pr.summary)}</div>`
                                    : ""
                                }`
                             : `<div class="admin-rel-meta">
                                  <a href="${esc(pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(pr.number)}</strong> ↗</a>
                                  <span class="admin-meta-chip">Direct PR</span>
                                </div>
                                <div class="admin-rel-title">${esc(pr.title)}</div>
                                ${pr.summary ? `<div class="admin-rel-summary">${esc(pr.summary)}</div>` : ""}`;

                           const prioCell = issue
                             ? canLabel
                               ? isIssueBusy
                                 ? `<span class="admin-muted">Saving…</span>`
                                 : `<div class="admin-prio-seg" role="group" aria-label="Priority for issue #${esc(num)}">
                                      <button type="button" class="admin-prio-opt ${prio === "P0" ? "is-p0-active" : ""}" data-set-issue-priority="${esc(num)}" data-priority-val="P0">P0</button>
                                      <button type="button" class="admin-prio-opt ${prio === "P1" ? "is-p1-active" : ""}" data-set-issue-priority="${esc(num)}" data-priority-val="P1">P1</button>
                                      <button type="button" class="admin-prio-opt ${prio.toLowerCase() === "prioritized" ? "is-prio-active" : ""}" data-set-issue-priority="${esc(num)}" data-priority-val="prioritized" title="Prioritized">✓</button>
                                      ${
                                        isPrio
                                          ? `<button type="button" class="admin-prio-opt admin-prio-clear" data-set-issue-priority="${esc(num)}" data-priority-val="" title="Remove priority">×</button>`
                                          : ""
                                      }
                                    </div>`
                               : `<div class="admin-rel-cell-stack">
                                    ${
                                      prio === "P0"
                                        ? `<span class="admin-prio-pill is-p0">🔥 P0</span>`
                                        : prio === "P1"
                                        ? `<span class="admin-prio-pill is-p1">⚡ P1</span>`
                                        : isPrio
                                        ? `<span class="admin-safe-deploy-pill">✓ Prioritized</span>`
                                        : `<span class="admin-meta-chip">Unlabeled</span>`
                                    }
                                    ${num > 0 ? `<a class="admin-muted-link" href="${esc(issue.url)}" target="_blank" rel="noopener">Edit on GitHub ↗</a>` : ""}
                                  </div>`
                             : `<span class="admin-muted">—</span>`;

                           const stageCell = `
                             <div class="admin-rel-cell-stack">
                               ${renderStageStepper(stage)}
                               ${
                                 pr
                                   ? `<div class="admin-rel-pr-line">
                                        <a href="${esc(pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(pr.number)}</strong> ↗</a>
                                        ${pr.draft ? `<span class="admin-meta-chip">Draft</span>` : `<span class="admin-meta-chip">Ready</span>`}
                                        ${needsRework ? `<span class="admin-meta-chip">🔁 Rework PR</span>` : ""}
                                        ${pr.branch ? `<code class="admin-branch-code">${esc(pr.branch)}</code>` : ""}
                                      </div>`
                                   : `<span class="admin-muted">${
                                       needsRework
                                         ? "Re-queued for hourly auto-fixer with admin feedback"
                                         : "Queued for hourly auto-fixer"
                                     }</span>`
                               }
                             </div>
                           `;

                           const rejectBtnHtml = canRejectPr
                             ? `<button type="button" class="btn btn-xs admin-btn-reject" data-open-reject-pr="${esc(pr.number)}" data-reject-issue="${esc(num)}" ${isPrBusy ? "disabled" : ""}>Reject</button>`
                             : "";

                           const actionCell =
                             stage === "publish"
                               ? `<div class="admin-rel-cell-stack">
                                    <span class="admin-safe-deploy-pill">✅ Queued for Rollout</span>
                                    <div class="admin-rel-btn-row">
                                      <button type="button" class="btn btn-ghost btn-xs" data-unapprove-pr="${esc(pr.number)}" ${isPrBusy ? "disabled" : ""}>${isPrBusy ? "Updating…" : "Hold"}</button>
                                      ${rejectBtnHtml}
                                    </div>
                                  </div>`
                               : stage === "staging"
                               ? `<div class="admin-rel-cell-stack">
                                    <div class="admin-rel-btn-row">
                                      <button type="button" class="btn btn-teal btn-sm" data-approve-pr="${esc(pr.number)}" ${isPrBusy ? "disabled" : ""}>${isPrBusy ? "Marking…" : "Mark Publish"}</button>
                                      ${rejectBtnHtml}
                                    </div>
                                    ${dep.stagingUrl ? `<a class="admin-muted-link" href="${esc(dep.stagingUrl)}" target="_blank" rel="noopener">Test on Staging ↗</a>` : ""}
                                  </div>`
                               : stage === "pr"
                               ? `<div class="admin-rel-cell-stack">
                                    <span class="admin-muted">Awaiting Staging deploy</span>
                                    ${rejectBtnHtml ? `<div class="admin-rel-btn-row">${rejectBtnHtml}</div>` : ""}
                                  </div>`
                               : `<span class="admin-muted">Waiting for PR</span>`;

                           return `
                             <tr>
                               <td class="admin-rel-req-col">${itemCell}</td>
                               <td>${prioCell}</td>
                               <td>${stageCell}</td>
                               <td class="admin-rel-action-col">${actionCell}</td>
                             </tr>
                           `;
                         })
                         .join("")}
                     </tbody>
                   </table>
                 </div>`
          }
        </div>

        <!-- Level 3: Older Unprioritized Issues (Collapsed by Default) -->
        <div class="admin-panel admin-collapsible ${adminState.olderExpanded ? "is-open" : ""}">
          <button type="button" id="btn-toggle-older" class="admin-collapse-trigger" aria-expanded="${adminState.olderExpanded}">
            <div class="admin-collapse-title-wrap">
              <span class="admin-collapse-chevron" aria-hidden="true">${adminState.olderExpanded ? "▾" : "▸"}</span>
              <div>
                <h2>Older Unprioritized Issues <span class="admin-count-pill">${olderIssues.length}</span></h2>
                <p class="admin-panel-sub">${
                  olderIssues.length > 0
                    ? "Open backlog older than 7 days — expand to triage and prioritize."
                    : "No older unprioritized issues in the backlog."
                }</p>
              </div>
            </div>
            <span class="admin-collapse-hint">${adminState.olderExpanded ? "Hide" : "Expand"}</span>
          </button>
          ${
            adminState.olderExpanded
              ? `<div class="admin-collapse-body">
                   ${
                     olderIssues.length > 0
                       ? `<div class="admin-collapse-toolbar">
                            <div class="admin-filter-pills" role="group" aria-label="Filter older issues">
                              <button type="button" class="admin-filter-pill ${adminState.olderKindFilter === "all" ? "is-active" : ""}" data-older-filter="all">All (${olderIssues.length})</button>
                              <button type="button" class="admin-filter-pill ${adminState.olderKindFilter === "bug" ? "is-active" : ""}" data-older-filter="bug">Bugs</button>
                              <button type="button" class="admin-filter-pill ${adminState.olderKindFilter === "feature" ? "is-active" : ""}" data-older-filter="feature">Ideas</button>
                            </div>
                          </div>`
                       : ""
                   }
                   ${
                     visibleOlderIssues.length === 0
                       ? `<div class="admin-empty">${
                           olderIssues.length === 0
                             ? "No older unprioritized issues in the backlog."
                             : "No older issues match this filter."
                         }</div>`
                       : `<div class="admin-triage-list">
                            ${visibleOlderIssues.map((issue) => renderTriageRow(issue)).join("")}
                          </div>`
                   }
                 </div>`
              : ""
          }
        </div>

        <!-- Level 4: Done Requests (Bottom of Page, Collapsed by Default) -->
        <div class="admin-panel admin-collapsible admin-done-panel ${adminState.doneExpanded ? "is-open" : ""}">
          <button type="button" id="btn-toggle-done" class="admin-collapse-trigger" aria-expanded="${adminState.doneExpanded}">
            <div class="admin-collapse-title-wrap">
              <span class="admin-collapse-chevron" aria-hidden="true">${adminState.doneExpanded ? "▾" : "▸"}</span>
              <div>
                <h2>Done Requests <span class="admin-count-pill">${doneItems.length}</span></h2>
                <p class="admin-panel-sub">Completed issues and pull requests shipped to Production.</p>
              </div>
            </div>
            <span class="admin-collapse-hint">${adminState.doneExpanded ? "Hide" : "Expand"}</span>
          </button>
          ${
            adminState.doneExpanded
              ? `<div class="admin-collapse-body">
                   ${
                     doneItems.length === 0
                       ? `<div class="admin-empty">No completed issues or merged pull requests yet.</div>`
                       : `<div class="admin-done-list">
                            ${doneItems
                              .map((item) => {
                                const when = fmtDoneDate(item.timestamp);
                                return `
                                  <div class="admin-done-row">
                                    <div class="admin-done-main">
                                      <div class="admin-rel-meta">
                                        <span class="admin-safe-deploy-pill">✓ Done</span>
                                        ${
                                          item.issue?.number
                                            ? `<a href="${esc(item.issue.url)}" target="_blank" rel="noopener"><strong>#${esc(item.issue.number)}</strong></a>`
                                            : ""
                                        }
                                        ${
                                          item.pr?.number
                                            ? `<a href="${esc(item.pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(item.pr.number)}</strong> ↗</a>`
                                            : ""
                                        }
                                        ${
                                          item.issue?.kind
                                            ? `<span class="admin-fb-kind ${item.issue.kind === "bug" ? "is-bug" : "is-feat"}">${item.issue.kind === "bug" ? "Bug" : "Idea"}</span>`
                                            : ""
                                        }
                                        ${when ? `<span class="admin-muted">${esc(when)}</span>` : ""}
                                      </div>
                                      <div class="admin-done-title">${esc(item.title)}</div>
                                      ${item.summary ? `<div class="admin-rel-summary">${esc(item.summary)}</div>` : ""}
                                    </div>
                                    <div class="admin-done-link">
                                      ${
                                        item.pr?.url
                                          ? `<a class="btn btn-ghost btn-xs" href="${esc(item.pr.url)}" target="_blank" rel="noopener">PR ↗</a>`
                                          : item.issue?.url
                                          ? `<a class="btn btn-ghost btn-xs" href="${esc(item.issue.url)}" target="_blank" rel="noopener">Issue ↗</a>`
                                          : ""
                                      }
                                    </div>
                                  </div>
                                `;
                              })
                              .join("")}
                          </div>`
                   }
                 </div>`
              : ""
          }
        </div>
    `;

    return `
      <section class="admin-wrap">
        <div class="admin-header">
          <div>
            ${
              !isReleasesTab
                ? `<div class="admin-status-row">
                     <span class="admin-live-pill ${h.draining ? "is-draining" : ""}">
                       <span class="admin-live-dot"></span>
                       ${h.draining ? "Draining" : "Live"} · ${esc(currentRev)}
                     </span>
                     <span class="admin-meta-chip">Uptime: ${esc(fmtUptime(h.uptimeSeconds))}</span>
                     ${updatedStr ? `<span class="admin-meta-chip">Updated ${esc(updatedStr)}</span>` : ""}
                   </div>`
                : ""
            }
            <h1>${isReleasesTab ? "Issues &amp; Releases" : "Arcade Analytics"}</h1>
            <p class="admin-sub">${
              isReleasesTab
                ? `Prioritize → Parallel Auto-Fix (:00) → Staging Validation → Prod Rollout (:30)${updatedStr ? ` · Updated ${esc(updatedStr)}` : ""}`
                : `Signed in as <strong>${esc(adminState.config?.user?.email || "Admin")}</strong>`
            }</p>
          </div>
          <div class="admin-actions">
            ${
              !isReleasesTab
                ? `<button id="btn-admin-autorefresh" class="btn btn-ghost btn-sm">
                     ${adminState.autoRefresh ? "⏱ Auto 10s: On" : "⏱ Auto 10s: Off"}
                   </button>`
                : ""
            }
            <button id="btn-admin-refresh" class="btn btn-ghost btn-sm" ${adminState.loading ? "disabled" : ""}>
              ${adminState.loading ? "Refreshing..." : "↻ Refresh"}
            </button>
            ${
              !isReleasesTab
                ? `<button id="btn-admin-recalc" class="btn btn-ghost btn-sm" title="Recompute daily Arcade Hub ranking now">🏆 Recalc Ranks</button>`
                : ""
            }
            <button id="btn-admin-logout" class="btn btn-ghost btn-sm">Sign Out</button>
          </div>
        </div>

        ${adminState.error ? `<div class="admin-alert-err">${esc(adminState.error)}</div>` : ""}

        ${isReleasesTab ? renderReleasesView() : `
        <!-- KPI Cards -->
        <div class="admin-kpi-grid">
          <div class="admin-kpi-card is-highlight">
            <div class="admin-kpi-label">Live Right Now</div>
            <div class="admin-kpi-val">${fmtNum(h.activePlayers)} <span class="admin-kpi-unit">players</span></div>
            <div class="admin-kpi-sub">${fmtNum(h.activeRooms)} room(s) · ${fmtNum(h.activeSse)} SSE · ${fmtNum(h.uniqueLiveIps)} IP(s)</div>
          </div>
          <div class="admin-kpi-card">
            <div class="admin-kpi-label">All-Time Plays</div>
            <div class="admin-kpi-val">${fmtNum(s.allTimePlays)}</div>
            <div class="admin-kpi-sub">${fmtNum(s.publishedGames)} published games</div>
          </div>
          <div class="admin-kpi-card">
            <div class="admin-kpi-label">Today (UTC)</div>
            <div class="admin-kpi-val">${fmtNum(s.today?.players)} <span class="admin-kpi-unit">players</span></div>
            <div class="admin-kpi-sub">${fmtNum(s.today?.rooms)} rooms · ${fmtNum(s.today?.rounds)} rounds</div>
          </div>
          <div class="admin-kpi-card">
            <div class="admin-kpi-label">Last 7 Days</div>
            <div class="admin-kpi-val">${fmtNum(s.last7d?.players)} <span class="admin-kpi-unit">players</span></div>
            <div class="admin-kpi-sub">${fmtNum(s.last7d?.rooms)} rooms · ${fmtNum(s.last7d?.rounds)} rounds</div>
          </div>
          <div class="admin-kpi-card">
            <div class="admin-kpi-label">Last 30 Days</div>
            <div class="admin-kpi-val">${fmtNum(s.last30d?.players)} <span class="admin-kpi-unit">players</span></div>
            <div class="admin-kpi-sub">${
              s.peakDailyPlayers > 0
                ? `Peak: ${fmtNum(s.peakDailyPlayers)} on ${esc(fmtShortDate(s.peakDailyDate))}`
                : `${fmtNum(s.last30d?.rooms)} rooms · ${fmtNum(s.last30d?.rounds)} rounds`
            }</div>
          </div>
          <div class="admin-kpi-card">
            <div class="admin-kpi-label">Player Feedback</div>
            <div class="admin-kpi-val">${fmtNum(fb.total)} <span class="admin-kpi-unit">open</span></div>
            <div class="admin-kpi-sub">${fmtNum(fb.bugs)} bugs · ${fmtNum(fb.features)} ideas${fb.githubConfigured ? " · GitHub live" : " · Local fallback"}</div>
          </div>
        </div>

        <!-- Live Rooms -->
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Live Rooms (${liveRooms.length})</h2>
              <p class="admin-panel-sub">Real-time active rooms on this revision</p>
            </div>
            ${
              liveRooms.length === 0
                ? `<span class="admin-safe-deploy-pill">✓ 0 active rooms — safe window for deploy</span>`
                : `<span class="admin-active-deploy-pill">● ${liveRooms.length} game(s) in progress</span>`
            }
          </div>
          ${
            liveRooms.length === 0
              ? `<div class="admin-empty">No live rooms are open right now.</div>`
              : `<div class="admin-table-wrap">
                   <table class="admin-table">
                     <thead>
                       <tr>
                         <th>Room</th>
                         <th>Game</th>
                         <th>Phase</th>
                         <th>Round</th>
                         <th>Players</th>
                         <th>SSE</th>
                         <th>Last Activity</th>
                       </tr>
                     </thead>
                     <tbody>
                       ${liveRooms
                         .map(
                           (r) => `
                         <tr>
                           <td><code class="admin-room-code">${esc(r.code)}</code></td>
                           <td><span class="admin-game-cell">${esc(r.gameIcon)} <strong>${esc(r.gameTitle)}</strong></span></td>
                           <td><span class="admin-phase-pill phase-${esc(r.phase)}">${esc(r.phase)}</span></td>
                           <td>${r.round > 0 ? `#${r.round}` : "—"}</td>
                           <td><strong>${r.playerCount}</strong> / ${r.maxPlayers} <span class="admin-muted">(${r.connectedCount} online)</span></td>
                           <td>${r.sseCount}</td>
                           <td class="admin-muted">${esc(fmtIdle(r.idleSeconds))}</td>
                         </tr>
                       `
                         )
                         .join("")}
                     </tbody>
                   </table>
                 </div>`
          }
        </div>

        <!-- Growth & Attribution Funnel -->
        ${renderGrowthFunnelPanel(d.growth)}

        <!-- Daily Activity Chart -->
        ${renderTimelineChart(d.timeline)}

        <!-- Per-Game Breakdown Table -->
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Game Performance (${games.length})</h2>
              <p class="admin-panel-sub">Daily ranking snapshot: ${esc(d.ranking?.date || "today")} (${d.ranking?.windowDays || 14}d decayed popularity)</p>
            </div>
          </div>
          <div class="admin-table-wrap">
            <table class="admin-table admin-sortable">
              <thead>
                <tr>
                  <th data-sort="rank">Rank${sortIcon("rank")}</th>
                  <th>Game</th>
                  <th data-sort="live">Live${sortIcon("live")}</th>
                  <th data-sort="plays">All-Time Plays${sortIcon("plays")}</th>
                  <th data-sort="r7">7d Rooms${sortIcon("r7")}</th>
                  <th data-sort="p7">7d Players${sortIcon("p7")}</th>
                  <th data-sort="rd7">7d Rounds${sortIcon("rd7")}</th>
                  <th data-sort="p30">30d Players${sortIcon("p30")}</th>
                  <th data-sort="pop">Pop Score${sortIcon("pop")}</th>
                  <th>Max</th>
                </tr>
              </thead>
              <tbody>
                ${games
                  .map((g) => {
                    const sharePct = Math.round(((g.plays || 0) / maxPlays) * 100);
                    return `
                      <tr>
                        <td>${g.rank != null ? `<span class="admin-rank-badge">#${g.rank}</span>` : "—"}</td>
                        <td>
                          <div class="admin-game-cell">
                            <span>${esc(g.icon)}</span>
                            <div>
                              <strong>${esc(g.title)}</strong>
                              <div class="admin-muted">${esc(g.template)} · ${fmtNum(g.itemCount)} items${g.published ? "" : " · draft"}</div>
                            </div>
                          </div>
                        </td>
                        <td>${
                          g.liveRooms > 0
                            ? `<span class="admin-live-inline">● ${g.liveRooms}r / ${g.livePlayers}p</span>`
                            : `<span class="admin-muted">—</span>`
                        }</td>
                        <td>
                          <div class="admin-plays-cell">
                            <strong>${fmtNum(g.plays)}</strong>
                            <div class="admin-mini-bar"><div style="width:${sharePct}%"></div></div>
                          </div>
                        </td>
                        <td>${fmtNum(g.last7d?.rooms)}</td>
                        <td><strong>${fmtNum(g.last7d?.players)}</strong></td>
                        <td>${fmtNum(g.last7d?.rounds)}</td>
                        <td>${fmtNum(g.last30d?.players)}</td>
                        <td>${Number(g.popularityScore || 0).toFixed(1)}</td>
                        <td>${g.maxPlayers}</td>
                      </tr>
                    `;
                  })
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Bottom Grid: Feedback + Capacity -->
        <div class="admin-two-col">
          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Recent Player Feedback</h2>
                <p class="admin-panel-sub">${
                  fb.githubConfigured
                    ? "Synced live with GitHub Issues"
                    : "Stored on server /data fallback (set GITHUB_TOKEN to auto-sync)"
                }</p>
              </div>
              <div style="display:flex;gap:6px;align-items:center;">
                <button type="button" class="btn btn-ghost btn-sm" data-open-releases="true">Manage →</button>
                ${
                  fb.repoIssuesUrl
                    ? `<a class="btn btn-ghost btn-sm" href="${esc(fb.repoIssuesUrl)}" target="_blank" rel="noopener">GitHub ↗</a>`
                    : ""
                }
              </div>
            </div>
            ${
              (fb.recent || []).length === 0
                ? `<div class="admin-empty">No open player issues or feature requests right now.</div>`
                : `<div class="admin-fb-list">
                     ${(fb.recent || [])
                       .map(
                         (item) => `
                       <div class="admin-fb-item">
                         <div class="admin-fb-top">
                           <span class="admin-fb-kind ${item.kind === "bug" ? "is-bug" : "is-feat"}">${
                             item.kind === "bug" ? "🐛 Bug" : "✨ Idea"
                           }</span>
                           <span class="admin-muted">${esc(item.game || "General")} · 👍 ${fmtNum(item.votes || 1)}</span>
                         </div>
                         <div class="admin-fb-title">
                           ${
                             item.url
                               ? `<a href="${esc(item.url)}" target="_blank" rel="noopener">${esc(item.title)}</a>`
                               : esc(item.title)
                           }
                         </div>
                       </div>
                     `
                       )
                       .join("")}
                   </div>`
            }
          </div>

          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Server Capacity &amp; Limits</h2>
                <p class="admin-panel-sub">Shared-Wi-Fi &amp; party headroom</p>
              </div>
            </div>
            <div class="admin-cap-list">
              ${renderCapRow("Active Rooms", h.activeRooms || 0, lim.maxRooms || 2000)}
              ${renderCapRow("Global Live SSE Connections", h.activeSse || 0, lim.maxSseGlobal || 3000)}
              <div class="admin-cap-kv"><span>Default / Hard Max Players per Room</span><strong>${lim.defaultMaxPlayers || 40} / ${lim.maxPlayersPerRoom || 50}</strong></div>
              <div class="admin-cap-kv"><span>Max SSE per Room</span><strong>${fmtNum(lim.maxSsePerRoom || 120)}</strong></div>
              <div class="admin-cap-kv"><span>Max SSE per Shared Wi-Fi IP</span><strong>${fmtNum(lim.maxSsePerIp || 200)}</strong></div>
              <div class="admin-cap-kv"><span>Active Revision</span><code>${esc(currentRev)}</code></div>
              ${
                gitRef || shortSha || prNumber
                  ? `<div class="admin-cap-kv"><span>Deployed Ref / Commit</span><span>${gitRef ? `<code>${esc(gitRef)}</code>` : ""}${shortSha ? ` · <code>${esc(shortSha)}</code>` : ""}${prNumber ? ` · <a href="${esc(prUrl)}" target="_blank" rel="noopener">PR #${esc(prNumber)} ↗</a>` : ""}</span></div>`
                  : ""
              }
              ${
                dep.stagingUrl
                  ? `<div class="admin-cap-kv"><span>Staging Preview</span><a href="${esc(dep.stagingUrl)}" target="_blank" rel="noopener">Open Staging ↗</a></div>`
                  : ""
              }
            </div>
          </div>
        </div>
        `}
      </section>
      ${renderRejectModal()}
      ${renderReleaseRejectModal()}
    `;
  }

  function renderReleaseRejectModal() {
    const m = adminState.releaseRejectModal;
    if (!m) return "";
    const dep = adminState.data?.deployment || {};
    const stagedPrs = (dep.openPrs || []).filter((p) => p.onStaging);
    const selectedSet = new Set((m.selectedPrs || []).map((n) => Number(n)));
    const keptPrs = stagedPrs.filter((p) => !selectedSet.has(Number(p.number)));
    const isBusy = adminState.busyKey === "release-reject";
    return `
      <div class="modal admin-reject-modal" role="dialog" aria-modal="true" aria-labelledby="admin-rel-reject-title">
        <div class="modal-backdrop" data-close-release-reject="true"></div>
        <div class="modal-card admin-reject-modal-card">
          <div class="modal-header">
            <h2 id="admin-rel-reject-title">Reject &amp; Roll Back Selected PRs</h2>
            <button type="button" class="icon-btn" data-close-release-reject="true" aria-label="Close" ${isBusy ? "disabled" : ""}>✕</button>
          </div>
          <form id="admin-release-reject-form" class="modal-body">
            <div class="admin-reject-context">
              <p class="admin-reject-hint" style="margin-top:0;">
                Select <strong>only</strong> the PR(s) to reject and roll back from Staging. Only selected PRs will be tagged <code>release-rejected</code>, commented, closed, and re-queued for rework. Unselected PRs stay clean and are automatically included in the next Staging rollout.
              </p>
              <div class="admin-rel-pr-checklist">
                ${stagedPrs
                  .map((pr) => {
                    const checked = selectedSet.has(Number(pr.number));
                    return `
                      <label class="admin-rel-pr-check ${checked ? "is-selected" : ""}">
                        <input type="checkbox" data-toggle-rel-reject-pr="${esc(pr.number)}" ${checked ? "checked" : ""} ${isBusy ? "disabled" : ""} />
                        <span>
                          <strong>PR #${esc(pr.number)}</strong> · ${esc(pr.title)}
                          ${pr.branch ? ` <code class="admin-branch-code">${esc(pr.branch)}</code>` : ""}
                        </span>
                      </label>
                    `;
                  })
                  .join("")}
              </div>
              <div class="admin-rel-impact-row">
                <span class="admin-prio-pill is-p0">Reject &amp; roll back: ${
                  selectedSet.size > 0 ? [...selectedSet].sort((a, b) => a - b).map((n) => `#${n}`).join(", ") : "None"
                }</span>
                <span class="admin-safe-deploy-pill">Included in next Staging rollout: ${
                  keptPrs.length > 0 ? keptPrs.map((p) => `#${p.number}`).join(", ") : "None"
                }</span>
              </div>
            </div>
            ${m.error ? `<div class="admin-alert admin-alert-err">${esc(m.error)}</div>` : ""}
            <div>
              <label class="field-label" for="admin-rel-reject-feedback">Rejection Reason / Required Fix</label>
              <textarea
                id="admin-rel-reject-feedback"
                class="text-input admin-reject-textarea"
                rows="4"
                maxlength="4000"
                placeholder="Describe what failed on Staging or what the selected PR(s) need to fix..."
                required
                ${isBusy ? "disabled" : ""}
              >${esc(m.feedback || "")}</textarea>
            </div>
            <div class="admin-reject-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-close-release-reject="true" ${isBusy ? "disabled" : ""}>Cancel</button>
              <button type="submit" class="btn btn-sm admin-btn-reject-submit" ${isBusy || selectedSet.size === 0 ? "disabled" : ""}>
                ${isBusy ? "Rejecting Selected PRs…" : `Reject ${selectedSet.size} Selected PR${selectedSet.size === 1 ? "" : "s"}`}
              </button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  function renderRejectModal() {
    const r = adminState.rejectPr;
    if (!r) return "";
    const isBusy = adminState.busyKey === `pr-${r.prNumber}`;
    const hasIssue = Number(r.issueNumber || 0) > 0;
    return `
      <div class="modal admin-reject-modal" role="dialog" aria-modal="true" aria-labelledby="admin-reject-title">
        <div class="modal-backdrop" data-close-reject-modal="true"></div>
        <div class="modal-card admin-reject-modal-card">
          <div class="modal-header">
            <h2 id="admin-reject-title">Reject PR #${esc(r.prNumber)}</h2>
            <button type="button" class="icon-btn" data-close-reject-modal="true" aria-label="Close" ${isBusy ? "disabled" : ""}>✕</button>
          </div>
          <form id="admin-reject-form" class="modal-body">
            <div class="admin-reject-context">
              <div class="admin-rel-title">${esc(r.title)}</div>
              <div class="admin-rel-meta" style="margin-top:4px;">
                ${r.branch ? `<code class="admin-branch-code">${esc(r.branch)}</code>` : ""}
                ${hasIssue ? `<span class="admin-meta-chip">Issue #${esc(r.issueNumber)}</span>` : `<span class="admin-meta-chip">Will create rework issue</span>`}
              </div>
              <p class="admin-reject-hint">
                ${
                  hasIssue
                    ? `Closing PR #${esc(r.prNumber)} will post your description to Issue #${esc(r.issueNumber)}, keep it prioritized (<code>needs-rework</code>), and re-queue it for the issue fixer to code, open a new PR, and push to Staging.`
                    : `Closing PR #${esc(r.prNumber)} will create a new prioritized rework issue with your description and queue it for the issue fixer to code, open a new PR, and push to Staging.`
                }
              </p>
            </div>
            ${adminState.rejectError ? `<div class="admin-alert admin-alert-err">${esc(adminState.rejectError)}</div>` : ""}
            <div>
              <label class="field-label" for="admin-reject-feedback">What still needs to be fixed?</label>
              <textarea
                id="admin-reject-feedback"
                class="text-input admin-reject-textarea"
                rows="5"
                maxlength="4000"
                placeholder="Describe what didn't work on Staging, steps to reproduce, or additional requirements..."
                required
                ${isBusy ? "disabled" : ""}
              >${esc(adminState.rejectFeedback)}</textarea>
            </div>
            <div class="admin-reject-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-close-reject-modal="true" ${isBusy ? "disabled" : ""}>Cancel</button>
              <button type="submit" class="btn btn-sm admin-btn-reject-submit" ${isBusy ? "disabled" : ""}>${isBusy ? "Rejecting & Re-queuing…" : "Reject PR & Request Rework"}</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }

  function renderCapRow(label, cur, max) {
    const pct = Math.min(100, Math.round((Number(cur || 0) / Math.max(1, Number(max || 1))) * 100));
    return `
      <div class="admin-cap-row">
        <div class="admin-cap-head">
          <span>${esc(label)}</span>
          <strong>${fmtNum(cur)} / ${fmtNum(max)} (${pct}%)</strong>
        </div>
        <div class="admin-cap-bar"><div style="width:${pct}%"></div></div>
      </div>
    `;
  }

  function renderInner() {
    if (!adminState.config) {
      return `<div class="admin-loading">${adminState.error ? esc(adminState.error) : "Loading Admin Analytics..."}</div>`;
    }
    if (!adminState.config.authenticated) {
      return renderAuthGate();
    }
    return renderDashboard();
  }

  function bindInnerEvents() {
    document.getElementById("admin-code-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const code = (document.getElementById("admin-passcode")?.value || "").trim();
      if (!code) return;
      adminState.loading = true;
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/login", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      adminState.loading = false;
      if (!res.ok) {
        adminState.error = res.data?.error || "Invalid passcode.";
        repaint();
        return;
      }
      adminState.token = res.data?.token || "";
      adminState.config = { ...(adminState.config || {}), authenticated: true, user: res.data.user };
      window.ChaiAdminOnAuthChange?.(true);
      if (res.data?.overview) {
        adminState.data = res.data.overview;
        repaint();
      } else {
        await fetchOverview();
      }
      syncAutoRefresh();
    });

    document.getElementById("btn-admin-refresh")?.addEventListener("click", () => fetchOverview({ force: true }));

    document.getElementById("btn-admin-autorefresh")?.addEventListener("click", () => {
      adminState.autoRefresh = !adminState.autoRefresh;
      syncAutoRefresh();
      repaint();
    });

    document.getElementById("btn-admin-recalc")?.addEventListener("click", async () => {
      adminState.loading = true;
      repaint();
      const res = await apiJson("/api/analytics/refresh-ranking", {
        method: "POST",
        body: JSON.stringify({}),
      });
      adminState.loading = false;
      if (res.ok) {
        adminState.data = res.data;
      } else {
        adminState.error = res.data?.error || "Could not refresh ranking.";
      }
      repaint();
    });

    const handleApprovePublish = async () => {
      const dep = adminState.data?.deployment || {};
      const rev = dep.stagingRevision || adminState.data?.health?.revision || "local";
      const stagedPrs = (dep.openPrs || []).filter((p) => p.onStaging);
      const refLabel =
        stagedPrs.length > 0
          ? stagedPrs.map((p) => `#${p.number}`).join(", ")
          : dep.stagingGitRef || dep.gitRef || rev;
      if (!confirm(`Queue Staging build (${refLabel}) [${rev}] for the next hourly Production Blue/Green rollout?`)) return;
      adminState.busyKey = "promo-bulk";
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({
          action: "approve_all",
          revision: rev,
          gitRef: dep.stagingGitRef || dep.gitRef || "",
          gitSha: dep.stagingGitSha || dep.gitSha || "",
          prNumber: dep.prNumber || "",
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        showAdminToast(`Queued ${refLabel} for the next hourly Production rollout.`);
      } else {
        adminState.error = res.data?.error || "Could not mark revision for publish.";
      }
      repaint();
    };

    const handleApproveSinglePr = async (prNum) => {
      const dep = adminState.data?.deployment || {};
      const rev = dep.stagingRevision || adminState.data?.health?.revision || "local";
      const pr = (dep.openPrs || []).find((p) => Number(p.number) === Number(prNum));
      adminState.busyKey = `pr-${prNum}`;
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({
          action: "approve_pr",
          revision: rev,
          prNumber: Number(prNum),
          branch: pr?.branch || "",
          sha: pr?.sha || "",
          title: pr?.title || "",
          gitRef: dep.stagingGitRef || dep.gitRef || "",
          gitSha: dep.stagingGitSha || dep.gitSha || "",
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        showAdminToast(`PR #${prNum} marked for the next hourly Production rollout.`);
      } else {
        adminState.error = res.data?.error || `Could not approve PR #${prNum}.`;
      }
      repaint();
    };

    const handleUnapproveSinglePr = async (prNum) => {
      adminState.busyKey = `pr-${prNum}`;
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({
          action: "unapprove_pr",
          prNumber: Number(prNum),
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        showAdminToast(`PR #${prNum} removed from Production rollout queue.`);
      } else {
        adminState.error = res.data?.error || `Could not hold PR #${prNum}.`;
      }
      repaint();
    };

    const handleOpenRejectModal = (prNum, issueNum = 0) => {
      const dep = adminState.data?.deployment || {};
      const pr = (dep.openPrs || []).find((p) => Number(p.number) === Number(prNum));
      if (!pr) return;
      const linked = Number(issueNum || pr.linkedIssueNumber || 0);
      adminState.rejectPr = {
        prNumber: Number(pr.number),
        issueNumber: linked > 0 ? linked : 0,
        title: pr.title || `PR #${pr.number}`,
        branch: pr.branch || "",
      };
      adminState.rejectFeedback = "";
      adminState.rejectError = "";
      repaint();
      requestAnimationFrame(() => {
        document.getElementById("admin-reject-feedback")?.focus();
      });
    };

    const handleCloseRejectModal = () => {
      if (adminState.rejectPr && adminState.busyKey === `pr-${adminState.rejectPr.prNumber}`) return;
      adminState.rejectPr = null;
      adminState.rejectFeedback = "";
      adminState.rejectError = "";
      repaint();
    };

    const handleSubmitRejectPr = async (e) => {
      e.preventDefault();
      const r = adminState.rejectPr;
      if (!r) return;
      const feedbackEl = document.getElementById("admin-reject-feedback");
      const feedback = String(feedbackEl ? feedbackEl.value : adminState.rejectFeedback || "").trim();
      adminState.rejectFeedback = feedback;
      if (feedback.length < 3) {
        adminState.rejectError = "Please enter a brief description of what still needs to be fixed.";
        repaint();
        return;
      }
      adminState.busyKey = `pr-${r.prNumber}`;
      adminState.rejectError = "";
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({
          action: "reject_pr",
          prNumber: Number(r.prNumber),
          issueNumber: Number(r.issueNumber || 0),
          feedback,
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        const rej = res.data?.rejection || {};
        const issueRef = rej.issueNumber ? `Issue #${rej.issueNumber}` : "the issue pipeline";
        adminState.data = res.data;
        adminState.rejectPr = null;
        adminState.rejectFeedback = "";
        adminState.rejectError = "";
        showAdminToast(`PR #${r.prNumber} rejected and re-queued on ${issueRef} for rework.`);
      } else {
        adminState.rejectError = res.data?.error || `Could not reject PR #${r.prNumber}.`;
      }
      repaint();
    };

    const handleOpenReleaseRejectModal = () => {
      const dep = adminState.data?.deployment || {};
      const stagedPrs = (dep.openPrs || []).filter((p) => p.onStaging);
      if (!stagedPrs.length) return;
      const val = dep.stagingValidation || {};
      const failedHint =
        val.status === "validated" && !val.ok && Array.isArray(val.failedGames) && val.failedGames.length
          ? `Staging multiplayer validation failed for: ${val.failedGames.join(", ")}. `
          : "";
      adminState.releaseRejectModal = {
        selectedPrs: stagedPrs.length === 1 ? [Number(stagedPrs[0].number)] : [],
        feedback: failedHint,
        error: "",
      };
      repaint();
      requestAnimationFrame(() => {
        document.getElementById("admin-rel-reject-feedback")?.focus();
      });
    };

    const handleCloseReleaseRejectModal = () => {
      if (adminState.busyKey === "release-reject") return;
      adminState.releaseRejectModal = null;
      repaint();
    };

    const handleSubmitReleaseReject = async (e) => {
      e.preventDefault();
      const m = adminState.releaseRejectModal;
      if (!m) return;
      const fbEl = document.getElementById("admin-rel-reject-feedback");
      const feedback = String(fbEl ? fbEl.value : m.feedback || "").trim();
      m.feedback = feedback;
      const prNumbers = (m.selectedPrs || []).map((n) => Number(n)).filter((n) => n > 0);
      if (!prNumbers.length) {
        m.error = "Select at least one PR to reject.";
        repaint();
        return;
      }
      if (feedback.length < 3) {
        m.error = "Please enter a brief rejection reason for the selected PR(s).";
        repaint();
        return;
      }
      adminState.busyKey = "release-reject";
      m.error = "";
      adminState.error = "";
      repaint();
      const dep = adminState.data?.deployment || {};
      const val = dep.stagingValidation || {};
      const valSummary =
        val.status === "validated" && !val.ok && Array.isArray(val.failedGames) && val.failedGames.length
          ? `Failed games: ${val.failedGames.join(", ")} (${val.passed || 0} passed / ${val.failed || 0} failed)`
          : "";
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({
          action: "reject_release",
          prNumbers,
          feedback,
          validationSummary: valSummary,
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        const rr = res.data?.releaseRejection || {};
        const rejNums = (rr.rejectedPrNumbers || prNumbers).map((n) => `#${n}`).join(", ");
        const keptNums = (rr.keptForNextRelease || []).map((n) => `#${n}`).join(", ");
        adminState.data = res.data;
        adminState.releaseRejectModal = null;
        showAdminToast(
          keptNums
            ? `Rejected ${rejNums}. Kept ${keptNums} untouched for the next release.`
            : `Rejected ${rejNums} and re-queued for rework.`
        );
      } else {
        m.error = res.data?.error || "Could not reject selected PRs.";
      }
      repaint();
    };

    const handleCancelPublish = async () => {
      adminState.busyKey = "promo-bulk";
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/promotion", {
        method: "POST",
        body: JSON.stringify({ action: "cancel" }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        showAdminToast("Cleared Production rollout queue.");
      } else {
        adminState.error = res.data?.error || "Could not cancel queued publish.";
      }
      repaint();
    };

    const handleSetIssuePriority = async (issueNum, priorityVal) => {
      adminState.busyKey = `issue-${issueNum}`;
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/issue-priority", {
        method: "POST",
        body: JSON.stringify({
          issueNumber: Number(issueNum),
          priority: String(priorityVal || ""),
        }),
      });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        const msg = priorityVal
          ? `Issue #${issueNum} marked ${priorityVal} — in Release Pipeline.`
          : `Priority removed from issue #${issueNum}.`;
        showAdminToast(msg);
      } else {
        adminState.error = res.data?.error || `Could not update priority for issue #${issueNum}.`;
      }
      repaint();
    };

    document.querySelectorAll("[data-open-releases]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.activeTab = "releases";
        syncAutoRefresh();
        window.ChaiAdminOnTabChange?.("releases");
        repaint();
      })
    );

    document.querySelectorAll("[data-pipeline-filter]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.pipelineFilter = el.dataset.pipelineFilter || "all";
        repaint();
      })
    );

    document.querySelectorAll("[data-new-filter]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.newKindFilter = el.dataset.newFilter || "all";
        repaint();
      })
    );

    document.querySelectorAll("[data-older-filter]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.olderKindFilter = el.dataset.olderFilter || "all";
        repaint();
      })
    );

    document.getElementById("btn-toggle-older")?.addEventListener("click", () => {
      adminState.olderExpanded = !adminState.olderExpanded;
      repaint();
    });

    document.getElementById("btn-toggle-done")?.addEventListener("click", () => {
      adminState.doneExpanded = !adminState.doneExpanded;
      repaint();
    });

    document.getElementById("btn-admin-publish")?.addEventListener("click", handleApprovePublish);
    document.querySelectorAll("[data-admin-publish]").forEach((el) => el.addEventListener("click", handleApprovePublish));
    document.getElementById("btn-admin-cancel-publish")?.addEventListener("click", handleCancelPublish);
    document.querySelectorAll("[data-admin-cancel-publish]").forEach((el) => el.addEventListener("click", handleCancelPublish));
    document.querySelectorAll("[data-approve-pr]").forEach((el) =>
      el.addEventListener("click", () => handleApproveSinglePr(el.dataset.approvePr))
    );
    document.querySelectorAll("[data-unapprove-pr]").forEach((el) =>
      el.addEventListener("click", () => handleUnapproveSinglePr(el.dataset.unapprovePr))
    );
    document.querySelectorAll("[data-open-release-reject]").forEach((el) =>
      el.addEventListener("click", handleOpenReleaseRejectModal)
    );
    document.querySelectorAll("[data-close-release-reject]").forEach((el) =>
      el.addEventListener("click", handleCloseReleaseRejectModal)
    );
    document.querySelectorAll("[data-toggle-rel-reject-pr]").forEach((el) =>
      el.addEventListener("change", () => {
        const m = adminState.releaseRejectModal;
        if (!m) return;
        const num = Number(el.dataset.toggleRelRejectPr || 0);
        const cur = new Set((m.selectedPrs || []).map((x) => Number(x)));
        if (el.checked) cur.add(num);
        else cur.delete(num);
        m.selectedPrs = [...cur].sort((a, b) => a - b);
        repaint();
      })
    );
    document.getElementById("admin-rel-reject-feedback")?.addEventListener("input", (e) => {
      if (adminState.releaseRejectModal) {
        adminState.releaseRejectModal.feedback = e.target.value || "";
      }
    });
    document.getElementById("admin-release-reject-form")?.addEventListener("submit", handleSubmitReleaseReject);
    document.querySelectorAll("[data-open-reject-pr]").forEach((el) =>
      el.addEventListener("click", () =>
        handleOpenRejectModal(el.dataset.openRejectPr, el.dataset.rejectIssue || 0)
      )
    );
    document.querySelectorAll("[data-close-reject-modal]").forEach((el) =>
      el.addEventListener("click", handleCloseRejectModal)
    );
    document.getElementById("admin-reject-feedback")?.addEventListener("input", (e) => {
      adminState.rejectFeedback = e.target.value || "";
    });
    document.getElementById("admin-reject-form")?.addEventListener("submit", handleSubmitRejectPr);
    document.querySelector(".admin-reject-modal")?.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleCloseRejectModal();
      }
    });
    document.querySelectorAll("[data-set-issue-priority]").forEach((el) =>
      el.addEventListener("click", () =>
        handleSetIssuePriority(el.dataset.setIssuePriority, el.dataset.priorityVal || "")
      )
    );

    document.getElementById("btn-admin-logout")?.addEventListener("click", async () => {
      stopAutoRefresh();
      await apiJson("/api/analytics/logout", { method: "POST", body: JSON.stringify({}) });
      try {
        window.google?.accounts?.id?.disableAutoSelect();
      } catch {}
      adminState.token = "";
      adminState.config = { ...(adminState.config || {}), authenticated: false, user: null };
      adminState.data = null;
      window.ChaiAdminOnAuthChange?.(false);
      repaint();
    });

    document.querySelectorAll("[data-admin-metric]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.metric = btn.dataset.adminMetric || "players";
        repaint();
      });
    });

    document.querySelectorAll("[data-admin-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.rangeDays = Number(btn.dataset.adminRange) === 30 ? 30 : 14;
        repaint();
      });
    });

    document.querySelectorAll("[data-growth-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.growthRange = Number(btn.dataset.growthRange) === 7 ? 7 : 30;
        repaint();
      });
    });

    document.querySelectorAll("[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.dataset.sort;
        if (adminState.sortBy === col) {
          adminState.sortDir = adminState.sortDir === "asc" ? "desc" : "asc";
        } else {
          adminState.sortBy = col;
          adminState.sortDir = col === "rank" ? "asc" : "desc";
        }
        repaint();
      });
    });
  }

  window.ChaiAdmin = {
    getActiveTab() {
      return adminState.activeTab || "analytics";
    },
    setActiveTab(tab, { silent = false } = {}) {
      const normalized = tab === "releases" ? "releases" : "analytics";
      adminState.activeTab = normalized;
      syncAutoRefresh();
      if (!silent) {
        window.ChaiAdminOnTabChange?.(normalized);
        repaint();
      }
    },
    renderFullView() {
      return `<div id="admin-analytics-root">${renderInner()}</div>`;
    },
    mountFullView() {
      adminState.mounted = true;
      if (!adminState.config) {
        fetchConfig();
      } else {
        repaint();
        if (adminState.config.authenticated) {
          fetchOverview({ silent: Boolean(adminState.data) });
          syncAutoRefresh();
        }
      }
    },
    unmount() {
      adminState.mounted = false;
      stopAutoRefresh();
    },
  };
})();
