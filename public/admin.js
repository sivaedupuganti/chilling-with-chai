(() => {
  "use strict";

  const adminState = {
    loading: false,
    signingOut: false,
    busyKey: "",
    rejectingNum: 0, // issue whose reject form is open
    rejectReason: "",
    token: "",
    config: null,
    data: null,
    error: "",
    metric: "players", // players | rooms | rounds
    rangeDays: 14, // 14 | 30
    growthRange: 30, // 7 | 30
    gameFunnelRange: 30, // 7 | 30
    gameFunnelSortBy: "rooms", // game | rooms | activation | completion | replay | avgRounds | avgPlayers
    gameFunnelSortDir: "desc",
    partyDailyOpen: false,
    placesPeriod: "30d", // "30d" | "7d" | "YYYY-MM-DD"
    activeTab: "", // "analytics" | "releases" (driven by top-level menu)
    pipelineFilter: "all", // all | pr | claimed | prioritized
    newKindFilter: "all", // all | bug | feature
    olderKindFilter: "all", // all | bug | feature
    olderExpanded: false,
    rejectedExpanded: false,
    doneExpanded: false,
    inviteCode: "",
    inviteEmail: "",
    inviteMode: false,
    inviteFromUrl: false,
    adminAccessExpanded: false,
    inviteEmailInput: "",
    inviteApprover: false,
    inviteGithubInput: "",
    hostSilentInput: null, // what Admin is typing; null shows the saved value
    stagingReportInput: null, // the same for the link to the screens of the Staging report
    lastCreatedInvite: null,
    openVersionIds: {}, // which "Version details" are open: { staging, production, results, report }
    sortBy: "rank", // rank | plays | p7 | r7 | rd7 | p30 | pop | live
    sortDir: "asc",
    insightsRange: 30, // 7 | 30
    roomWindow: "now", // now | 30m | 1h
    autoRefresh: true,
    refreshTimer: null,
    gsiLoading: false,
    mounted: false,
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
    if (!adminState.mounted || !adminState.autoRefresh || !adminState.config?.authenticated || adminState.signingOut) return;
    const intervalMs = adminState.activeTab === "releases" ? 60000 : 10000;
    adminState.refreshTimer = setInterval(refreshIfIdle, intervalMs);
  }

  function readInviteFromUrl() {
    try {
      const search = window.location?.search || "";
      if (!search || typeof URLSearchParams !== "function") return "";
      const raw = (new URLSearchParams(search).get("invite") || "").trim().toUpperCase();
      return raw.replace(/[^A-Z0-9_-]/g, "").slice(0, 32);
    } catch {
      return "";
    }
  }

  function syncInviteFromUrl() {
    const code = readInviteFromUrl();
    if (code) {
      adminState.inviteCode = code;
      adminState.inviteFromUrl = true;
      adminState.inviteMode = true;
      adminState.inviteApprover = /[?&]approve=1(&|$)/.test(window.location?.search || "");
    }
  }

  function syncLastCreatedInvite(overview) {
    const created = adminState.lastCreatedInvite;
    if (!created?.code) return;
    const pending = overview?.adminAccess?.pendingInvites;
    if (Array.isArray(pending) && !pending.some((inv) => inv.code === created.code)) {
      adminState.lastCreatedInvite = null;
    }
  }

  function fmtExpiry(expiresAt) {
    const ts = Number(expiresAt || 0);
    if (!ts) return "Single-use";
    const diffMs = ts - Date.now();
    if (diffMs <= 0) return "Expired";
    const diffHr = Math.ceil(diffMs / 3600000);
    if (diffHr >= 48) return `Expires in ${Math.round(diffHr / 24)}d`;
    if (diffHr >= 1) return `Expires in ${diffHr}h`;
    return "Expiring soon";
  }

  function buildInviteUrl(invitePath) {
    const path = String(invitePath || "");
    if (!path) return "";
    if (/^https?:\/\//i.test(path)) return path;
    const origin = window.location?.origin || "";
    return origin ? `${origin}${path}` : path;
  }

  async function copyInviteLink(invitePath) {
    const fullUrl = buildInviteUrl(invitePath);
    if (!fullUrl) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(fullUrl);
        showAdminToast("Invite link copied.");
        return;
      }
    } catch {}
    try {
      const ta = document.createElement("textarea");
      ta.value = fullUrl;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand?.("copy");
      document.body.removeChild(ta);
      if (ok) {
        showAdminToast("Invite link copied.");
        return;
      }
    } catch {}
    showAdminToast(`Copy link: ${fullUrl}`);
  }

  function refreshIfIdle() {
    if (
      adminState.mounted &&
      adminState.config?.authenticated &&
      !adminState.signingOut &&
      !adminState.busyKey &&
      !document.activeElement?.matches?.("[data-reject-reason], [data-admin-invite-email], [data-host-silent], [data-staging-report]") && // a redraw would interrupt a phone keyboard
      document.visibilityState !== "hidden"
    ) {
      fetchOverview({ silent: true });
    }
  }

  // Coming back from another tab (GitHub, Staging) shows the latest state at once, not after the next tick.
  document.addEventListener?.("visibilitychange", () => {
    if (adminState.autoRefresh) refreshIfIdle();
  });

  function captureFocusSelector(active) {
    if (!active) return "";
    if (active.dataset?.gfSort) return `[data-gf-sort="${active.dataset.gfSort}"]`;
    if (active.dataset?.sort) return `[data-sort="${active.dataset.sort}"]`;
    if (active.dataset?.gameFunnelRange) return `[data-game-funnel-range="${active.dataset.gameFunnelRange}"]`;
    if (active.dataset?.roomWindow) return `[data-room-window="${active.dataset.roomWindow}"]`;
    if (active.parentElement?.dataset?.roomFold) return `[data-room-fold="${active.parentElement.dataset.roomFold}"] > summary`;
    if (active.matches?.("[data-party-daily] > summary")) return "[data-party-daily] > summary";
    return "";
  }

  function repaint() {
    if (!adminState.mounted) return;
    const container = document.getElementById("admin-analytics-root");
    if (!container) return;
    // Keep the cursor where Admin is typing: the redraw replaces the input.
    const active = document.activeElement;
    const typing = active?.matches?.("[data-reject-reason], [data-admin-invite-email], [data-host-silent], [data-staging-report]") ? active : null;
    const cursor = typing && [typing.selectionStart, typing.selectionEnd, typing.selectionDirection];
    const focusSelector = typing ? "" : captureFocusSelector(active);
    container.innerHTML = renderInner();
    bindInnerEvents();
    const box = typing && document.getElementById(typing.id);
    if (box) {
      box.focus({ preventScroll: true });
      try {
        if (cursor && cursor[0] != null && cursor[1] != null) {
          box.setSelectionRange(...cursor);
        }
      } catch {}
      box.scrollTop = typing.scrollTop;
    } else if (focusSelector) {
      document.querySelector?.(focusSelector)?.focus?.({ preventScroll: true });
    }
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
          const payload = { idToken: resp.credential };
          if (adminState.inviteCode) payload.inviteCode = adminState.inviteCode;
          const r = await apiJson("/api/analytics/login", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          adminState.loading = false;
          if (!r.ok) {
            adminState.error = r.data?.error || "Google sign-in failed.";
            repaint();
            return;
          }
          adminState.token = r.data?.token || "";
          adminState.inviteCode = "";
          adminState.inviteFromUrl = false;
          adminState.inviteMode = false;
          adminState.inviteEmail = "";
          adminState.config = { ...(adminState.config || {}), authenticated: true, user: r.data.user };
          window.ChaiAdminOnAuthChange?.(true);
          if (r.data?.overview) {
            adminState.data = r.data.overview;
            syncLastCreatedInvite(adminState.data);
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
    const res = await apiJson(`/api/analytics/overview?${qs}`).catch(() => null);
    adminState.loading = false;
    if (res?.status === 401 || res?.status === 403) {
      adminState.token = "";
      adminState.config = { ...(adminState.config || {}), authenticated: false, user: null };
      adminState.data = null;
      window.ChaiAdminOnAuthChange?.(false);
      stopAutoRefresh();
      repaint();
      return;
    }
    if (!res?.ok) {
      adminState.error = res?.data?.error || "Failed to load analytics.";
      repaint();
      return;
    }
    adminState.data = res.data;
    syncLastCreatedInvite(adminState.data);
    repaint();
    if (force) {
      showAdminToast("Refreshed latest GitHub & Staging status.");
    }
  }

  function renderAuthGate() {
    const cfg = adminState.config || {};
    const hasInviteBanner = Boolean(adminState.inviteFromUrl || adminState.inviteCode);
    const showInviteForm = Boolean(cfg.passcodeEnabled && (adminState.inviteMode || adminState.inviteFromUrl));
    return `
      <section class="admin-auth-wrap">
        <div class="admin-auth-card">
          <div class="admin-auth-badge">${hasInviteBanner ? "🔒 Admin Invite" : "🔒 Admins Only"}</div>
          <h1>Arcade Admin</h1>
          ${
            hasInviteBanner
              ? `<div class="admin-invite-banner" role="status">${
                  adminState.inviteApprover
                    ? "You are invited to help run the arcade and approve releases. Sign in with the invited account; the next screen shows what to do."
                    : "You are invited as an admin. Sign in to accept."
                }</div>`
              : `<p class="admin-auth-sub">This view is restricted to the owner and invited admins.</p>`
          }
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
              ? `<div class="admin-divider">${showInviteForm ? "or accept invite with email" : `or sign in with Owner Passcode${cfg.isStaging ? " (Staging)" : ""}`}</div>`
              : ""
          }

          ${
            cfg.passcodeEnabled
              ? showInviteForm
                ? `<form id="admin-invite-login-form" class="admin-code-form">
                     <label class="field-label" for="admin-invite-login-code">Invite Code</label>
                     <input id="admin-invite-login-code" class="text-input" type="text" placeholder="Enter invite code" autocomplete="one-time-code" value="${esc(adminState.inviteCode)}" required />
                     <label class="field-label" for="admin-invite-login-email">Invited Email</label>
                     <input id="admin-invite-login-email" class="text-input" type="email" placeholder="you@example.com" autocomplete="email" value="${esc(adminState.inviteEmail)}" required />
                     <button type="submit" class="btn btn-gold" ${adminState.loading ? "disabled" : ""}>
                       ${adminState.loading ? "Signing in..." : "Sign In"}
                     </button>
                   </form>
                   <button type="button" id="btn-toggle-invite-mode" class="btn btn-ghost btn-sm admin-invite-toggle">Use owner passcode instead</button>`
                : `<form id="admin-code-form" class="admin-code-form">
                     <label class="field-label" for="admin-passcode">Owner Passcode</label>
                     <input id="admin-passcode" class="text-input" type="password" placeholder="Enter owner passcode" autocomplete="current-password" required />
                     <button type="submit" class="btn btn-gold" ${adminState.loading ? "disabled" : ""}>
                       ${adminState.loading ? "Signing in..." : "Sign In"}
                     </button>
                   </form>
                   <button type="button" id="btn-toggle-invite-mode" class="btn btn-ghost btn-sm admin-invite-toggle">Have an invite code?</button>`
              : ""
          }

          ${
            !cfg.googleEnabled && !cfg.passcodeEnabled
              ? `<div class="admin-alert-err">Admin authentication is not configured on this server (set <code>GOOGLE_CLIENT_ID</code> or <code>ADMIN_INVITE_CODE</code>).</div>`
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

  function renderPlacesPanel(data) {
    const periods = data?.periods || {};
    const name = periods[adminState.placesPeriod] ? adminState.placesPeriod : "30d";
    const tables = periods[name] || {};
    const days = Object.keys(periods).filter((k) => k.length === 10).sort().reverse();
    const options = [["30d", "Last 30 days"], ["7d", "Last 7 days"], ...days.map((d) => [d, `${fmtShortDate(d)} (UTC)`])]
      .map(([value, label]) => `<option value="${esc(value)}" ${value === name ? "selected" : ""}>${esc(label)}</option>`)
      .join("");
    const table = (title, columns, rows) => `
      <div class="admin-growth-subhead"><h3>${title}</h3></div>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr>${columns.map(([, label]) => `<th>${label}</th>`).join("")}<th>Visits</th><th>Devices</th><th>Rooms</th></tr></thead>
          <tbody>${rows
            .map((row) => `<tr>${columns.map(([key]) => `<td>${esc(row[key])}</td>`).join("")}<td>${fmtNum(row.visits)}</td><td>${fmtNum(row.devices)}</td><td>${fmtNum(row.rooms)}</td></tr>`)
            .join("")}</tbody>
        </table>
      </div>`;
    const country = ["country", "Country"];
    const region = ["region", "Region"];
    return `
      <div class="admin-panel">
        <div class="admin-panel-head">
          <div>
            <h2>Where players are (approximate)</h2>
            <p class="admin-panel-sub">City is approximate, especially on mobile data, iCloud Private Relay and VPNs. A region or city is named only after ${fmtNum(data?.minDevices)} devices there in one day; the rest are "Other". A device that returns on another day counts again.</p>
          </div>
          <select id="admin-places-period" aria-label="Period">${options}</select>
        </div>
        ${
          (tables.countries || []).length === 0
            ? `<div class="admin-empty">No visits in this period yet.</div>`
            : table("Countries", [country], tables.countries) +
              table("Regions", [country, region], tables.regions) +
              table("Cities", [country, region, ["city", "City"]], tables.cities)
        }
        <p class="admin-muted"><a href="https://db-ip.com/" target="_blank" rel="noopener">IP Geolocation by DB-IP</a></p>
      </div>`;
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
      { label: "Landing", sub: "Browser sessions", count: visits, conv: null, convLabel: "" },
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
            <span class="admin-muted">Unique Users</span>
            <strong>${fmtNum(totals.uniqueDevices)}</strong>
            <span class="admin-muted">in ${is7d ? "7" : "30"} days · ${fmtNum(g.today?.uniqueDevices)} today${g.uniqueDevicesSince ? ` · counted since ${esc(g.uniqueDevicesSince)}` : ""}</span>
          </div>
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
                       <th>Users</th>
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
                         <td><strong>${fmtNum(row.uniqueDevices)}</strong></td>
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

  function fmtAvg(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    return Number(val).toFixed(1);
  }

  function sortGameFunnelRows(rows) {
    const list = [...(rows || [])];
    const col = adminState.gameFunnelSortBy || "rooms";
    const dir = adminState.gameFunnelSortDir === "asc" ? 1 : -1;
    if (col === "game") {
      list.sort((a, b) => String(a.title || "").localeCompare(String(b.title || "")) * dir);
      return list;
    }
    const valOf = (r) => {
      switch (col) {
        case "activation":
          return r.activationRatePct;
        case "completion":
          return r.completionRatePct;
        case "replay":
          return r.replayRatePct;
        case "avgRounds":
          return r.avgRounds;
        case "avgPlayers":
          return r.avgPlayers;
        case "rooms":
        default:
          return r.roomsCreated ?? 0;
      }
    };
    list.sort((a, b) => {
      const va = valOf(a);
      const vb = valOf(b);
      const aNull = va === null || va === undefined || Number.isNaN(Number(va));
      const bNull = vb === null || vb === undefined || Number.isNaN(Number(vb));
      if (aNull && bNull) return String(a.title || "").localeCompare(String(b.title || ""));
      if (aNull) return 1;
      if (bNull) return -1;
      const diff = Number(va) - Number(vb);
      if (diff !== 0) return diff * dir;
      const roomsDiff = Number(b.roomsCreated || 0) - Number(a.roomsCreated || 0);
      if (roomsDiff !== 0) return roomsDiff;
      return String(a.title || "").localeCompare(String(b.title || ""));
    });
    return list;
  }

  function renderPerGameFunnelSection(growth) {
    const g = growth || {};
    const is7d = adminState.gameFunnelRange === 7;
    const windowLabel = is7d ? "last 7 days" : "last 30 days";
    const rawFunnel = Array.isArray(is7d ? g.gameFunnel7d : g.gameFunnel30d)
      ? (is7d ? g.gameFunnel7d : g.gameFunnel30d)
      : [];
    const funnelRows = sortGameFunnelRows(rawFunnel);
    const totalRooms = funnelRows.reduce((acc, r) => acc + Number(r.roomsCreated || 0), 0);

    const dropOffRows = [...rawFunnel]
      .filter((r) => Number(r.dropOff?.total || 0) > 0)
      .sort((a, b) => {
        const diff = Number(b.dropOff?.total || 0) - Number(a.dropOff?.total || 0);
        if (diff !== 0) return diff;
        return String(a.title || "").localeCompare(String(b.title || ""));
      });

    const partyData = (is7d ? g.partySizes7d : g.partySizes30d) || {};
    const partyTotal = Number(partyData.total || 0);
    const partyBuckets = Array.isArray(partyData.buckets) ? partyData.buckets : [];
    const partyDailyAll = Array.isArray(g.partySizesDaily) ? g.partySizesDaily : [];
    const partyDailySlice = [...partyDailyAll.slice(is7d ? -7 : -30)].reverse();

    const switchesData = (is7d ? g.gameSwitches7d : g.gameSwitches30d) || {};
    const switchTotal = Number(switchesData.total || 0);
    const switchPairs = Array.isArray(switchesData.pairs) ? switchesData.pairs : [];
    const topSwitchCount = Math.max(1, ...switchPairs.map((p) => Number(p.count || 0)));

    const gfSortIcon = (col) =>
      adminState.gameFunnelSortBy === col ? (adminState.gameFunnelSortDir === "asc" ? " ▲" : " ▼") : "";
    const gfAriaSort = (col) =>
      adminState.gameFunnelSortBy === col
        ? adminState.gameFunnelSortDir === "asc"
          ? "ascending"
          : "descending"
        : "none";

    const renderRateCell = (pct, num, den) => {
      if (pct === null || pct === undefined || Number(den || 0) <= 0) {
        return `<td class="admin-muted">—</td>`;
      }
      return `<td title="${fmtNum(num)} / ${fmtNum(den)}"><strong>${fmtPct(pct)}</strong> <span class="admin-muted">(${fmtNum(num)})</span></td>`;
    };

    const renderDropOffCell = (pct, cnt, barCls) => {
      const width = pct === null || pct === undefined ? 0 : Math.min(100, Math.max(cnt > 0 ? 4 : 0, Math.round(Number(pct))));
      return `
        <td>
          <div class="admin-dropoff-cell">
            <div class="admin-dropoff-val"><strong>${fmtPct(pct)}</strong> <span class="admin-muted">(${fmtNum(cnt)})</span></div>
            <div class="admin-mini-bar"><div class="admin-dropoff-bar ${barCls}" style="width:${width}%"></div></div>
          </div>
        </td>
      `;
    };

    return `
      <!-- Per-Game Funnel & Drop-off -->
      <div class="admin-panel">
        <div class="admin-panel-head">
          <div>
            <h2>Per-Game Funnel &amp; Drop-off</h2>
            <p class="admin-panel-sub">Non-test room conversion and exit phases (${windowLabel}, UTC)</p>
          </div>
          <div class="admin-chart-controls">
            <div class="admin-seg" role="group" aria-label="Per-game funnel window">
              <button type="button" class="admin-seg-btn ${is7d ? "active" : ""}" data-game-funnel-range="7" aria-pressed="${is7d ? "true" : "false"}">7d</button>
              <button type="button" class="admin-seg-btn ${!is7d ? "active" : ""}" data-game-funnel-range="30" aria-pressed="${!is7d ? "true" : "false"}">30d</button>
            </div>
          </div>
        </div>

        ${
          totalRooms === 0
            ? `<div class="admin-empty">No non-test rooms recorded in this window yet.</div>`
            : `<div class="admin-table-wrap">
                 <table class="admin-table admin-sortable">
                   <thead>
                     <tr>
                       <th data-gf-sort="game" tabindex="0" aria-sort="${gfAriaSort("game")}">Game${gfSortIcon("game")}</th>
                       <th data-gf-sort="rooms" tabindex="0" aria-sort="${gfAriaSort("rooms")}">Rooms${gfSortIcon("rooms")}</th>
                       <th data-gf-sort="activation" tabindex="0" aria-sort="${gfAriaSort("activation")}">Activation${gfSortIcon("activation")}</th>
                       <th data-gf-sort="completion" tabindex="0" aria-sort="${gfAriaSort("completion")}">Completion${gfSortIcon("completion")}</th>
                       <th data-gf-sort="replay" tabindex="0" aria-sort="${gfAriaSort("replay")}">Replay${gfSortIcon("replay")}</th>
                       <th data-gf-sort="avgRounds" tabindex="0" aria-sort="${gfAriaSort("avgRounds")}">Avg Rounds${gfSortIcon("avgRounds")}</th>
                       <th data-gf-sort="avgPlayers" tabindex="0" aria-sort="${gfAriaSort("avgPlayers")}">Avg Players${gfSortIcon("avgPlayers")}</th>
                     </tr>
                   </thead>
                   <tbody>
                     ${funnelRows
                       .map(
                         (r) => `
                       <tr>
                         <td>
                           <div class="admin-game-cell">
                             <span>${esc(r.icon)}</span>
                             <strong>${esc(r.title)}</strong>
                           </div>
                         </td>
                         <td><strong>${fmtNum(r.roomsCreated)}</strong></td>
                         ${renderRateCell(r.activationRatePct, r.activatedRooms, r.roomsCreated)}
                         ${renderRateCell(r.completionRatePct, r.completedGames, r.activatedRooms)}
                         ${renderRateCell(r.replayRatePct, r.replays, r.completedGames)}
                         <td>${r.avgRounds != null ? `<strong>${fmtAvg(r.avgRounds)}</strong>` : `<span class="admin-muted">—</span>`}</td>
                         <td>${r.avgPlayers != null ? `<strong>${fmtAvg(r.avgPlayers)}</strong>` : `<span class="admin-muted">—</span>`}</td>
                       </tr>
                     `
                       )
                       .join("")}
                   </tbody>
                 </table>
               </div>`
        }

        <div class="admin-growth-subhead">
          <h3>Room Drop-off by Phase</h3>
        </div>
        ${
          dropOffRows.length === 0
            ? `<div class="admin-empty">No ended or idle rooms recorded in this window yet.</div>`
            : `<div class="admin-table-wrap">
                 <table class="admin-table">
                   <thead>
                     <tr>
                       <th>Game</th>
                       <th>Ended</th>
                       <th>Lobby</th>
                       <th>Round 1</th>
                       <th>Mid-game</th>
                       <th>Finished</th>
                     </tr>
                   </thead>
                   <tbody>
                     ${dropOffRows
                       .map((r) => {
                         const df = r.dropOff || {};
                         return `
                           <tr>
                             <td>
                               <div class="admin-game-cell">
                                 <span>${esc(r.icon)}</span>
                                 <strong>${esc(r.title)}</strong>
                               </div>
                             </td>
                             <td><strong>${fmtNum(df.total)}</strong></td>
                             ${renderDropOffCell(df.lobbyPct, df.lobby, "is-lobby")}
                             ${renderDropOffCell(df.round1Pct, df.round1, "is-round1")}
                             ${renderDropOffCell(df.midGamePct, df.midGame, "is-midgame")}
                             ${renderDropOffCell(df.finishedPct, df.finished, "is-finished")}
                           </tr>
                         `;
                       })
                       .join("")}
                   </tbody>
                 </table>
               </div>`
        }
      </div>

      <!-- Party Size Distribution & Top Game Switches -->
      <div class="admin-two-col">
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Party Size Distribution</h2>
              <p class="admin-panel-sub">Activated rooms (2+ players, 1+ round) by group size (${windowLabel}, UTC)</p>
            </div>
          </div>
          ${
            partyTotal === 0
              ? `<div class="admin-empty">No activated rooms (2+ players, 1+ round) in this window yet.</div>`
              : `<div class="admin-cap-list">
                   ${partyBuckets
                     .map((b) => {
                       const barPct =
                         b.sharePct === null || b.sharePct === undefined
                           ? 0
                           : Math.min(100, Math.max(b.count > 0 ? 3 : 0, Math.round(Number(b.sharePct))));
                       return `
                         <div class="admin-cap-row">
                           <div class="admin-cap-head">
                             <span>${esc(b.label)}</span>
                             <span><strong>${fmtNum(b.count)}</strong> <span class="admin-muted">(${fmtPct(b.sharePct)})</span></span>
                           </div>
                           <div class="admin-cap-bar"><div style="width:${barPct}%"></div></div>
                         </div>
                       `;
                     })
                     .join("")}
                 </div>
                 <details class="admin-party-daily" data-party-daily ${adminState.partyDailyOpen ? "open" : ""}>
                   <summary>Daily breakdown</summary>
                   <div class="admin-table-wrap admin-party-daily-wrap">
                     <table class="admin-table admin-compact-table">
                       <thead>
                         <tr>
                           <th>Date</th>
                           <th>2</th>
                           <th>3–4</th>
                           <th>5–8</th>
                           <th>9+</th>
                           <th>Total</th>
                         </tr>
                       </thead>
                       <tbody>
                         ${partyDailySlice
                           .map(
                             (day) => `
                           <tr>
                             <td>${esc(fmtShortDate(day.date))}</td>
                             <td>${fmtNum(day["2"])}</td>
                             <td>${fmtNum(day["3-4"])}</td>
                             <td>${fmtNum(day["5-8"])}</td>
                             <td>${fmtNum(day["9+"])}</td>
                             <td><strong>${fmtNum(day.total)}</strong></td>
                           </tr>
                         `
                           )
                           .join("")}
                       </tbody>
                     </table>
                   </div>
                 </details>`
          }
        </div>

        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Top Game Switches</h2>
              <p class="admin-panel-sub">${fmtNum(switchTotal)} back-to-back switches in the same room (${windowLabel}, UTC)</p>
            </div>
          </div>
          ${
            switchPairs.length === 0
              ? `<div class="admin-empty">No game switches recorded in this window yet.</div>`
              : `<div class="admin-table-wrap">
                   <table class="admin-table">
                     <thead>
                       <tr>
                         <th>Transition</th>
                         <th>Switches</th>
                         <th>Share</th>
                       </tr>
                     </thead>
                     <tbody>
                       ${switchPairs
                         .map((p) => {
                           const barPct = Math.max(4, Math.round((Number(p.count || 0) / topSwitchCount) * 100));
                           return `
                             <tr>
                               <td>
                                 <span class="admin-switch-pair">
                                   <span>${esc(p.fromIcon)} <strong>${esc(p.fromTitle)}</strong></span>
                                   <span class="admin-muted" aria-hidden="true">→</span>
                                   <span>${esc(p.toIcon)} <strong>${esc(p.toTitle)}</strong></span>
                                 </span>
                               </td>
                               <td>
                                 <div class="admin-plays-cell">
                                   <strong>${fmtNum(p.count)}</strong>
                                   <div class="admin-mini-bar"><div style="width:${barPct}%"></div></div>
                                 </div>
                               </td>
                               <td><strong>${fmtPct(p.sharePct)}</strong></td>
                             </tr>
                           `;
                         })
                         .join("")}
                     </tbody>
                   </table>
                 </div>`
          }
        </div>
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

  function renderPrivacyBucketBars(section, emptyLabel) {
    const buckets = Array.isArray(section?.buckets) ? section.buckets : [];
    if (buckets.length === 0) {
      return `<div class="admin-empty">${esc(emptyLabel)}</div>`;
    }
    return `
      <div class="admin-cap-list">
        ${buckets
          .map((b) => {
            const pct =
              b.sharePct === null || b.sharePct === undefined
                ? 0
                : Math.min(100, Math.max(b.count > 0 ? 3 : 0, Math.round(Number(b.sharePct))));
            return `
              <div class="admin-cap-row">
                <div class="admin-cap-head">
                  <span><strong>${esc(b.label)}</strong></span>
                  <span><strong>${fmtNum(b.count)}</strong> <span class="admin-muted">(${fmtPct(b.sharePct)})</span></span>
                </div>
                <div class="admin-cap-bar"><div style="width:${pct}%"></div></div>
              </div>
            `;
          })
          .join("")}
      </div>
    `;
  }

  function renderInsightsSection(insights) {
    const ins = insights || {};
    const is7d = adminState.insightsRange === 7;
    const windowLabel = is7d ? "last 7 days" : "last 30 days";
    const win = (is7d ? ins.last7d : ins.last30d) || {};
    const ret = win.retention || {};
    const sse = win.sse || {};
    const dc = win.dailyChallenge || {};
    const devMix = win.deviceMix || {};
    const devBuckets = Array.isArray(devMix.buckets) && devMix.buckets.length > 0
      ? devMix.buckets
      : [
          { key: "ios", label: "iOS", visits: 0, joins: 0, total: 0, sharePct: null },
          { key: "android", label: "Android", visits: 0, joins: 0, total: 0, sharePct: null },
          { key: "desktop", label: "Desktop", visits: 0, joins: 0, total: 0, sharePct: null },
          { key: "tv", label: "TV / Host Display", visits: 0, joins: 0, total: 0, sharePct: null },
        ];
    const landingRows = Array.isArray(win.landingPaths?.rows) ? win.landingPaths.rows : [];
    const peakData = win.peakPlayHours || {};
    const peakDays = Array.isArray(peakData.days) ? peakData.days : [];
    const peakSlot = peakData.peak || null;
    const peakMax = Math.max(1, Number(peakData.maxCount || 0));

    const sseRateHtml =
      sse.reconnectRatePerRoom === null || sse.reconnectRatePerRoom === undefined
        ? "—"
        : `${Number(sse.reconnectRatePerRoom).toFixed(2)} <span class="admin-kpi-unit">/ room</span>`;
    const dcCompletionHtml =
      dc.completionRatePct === null || dc.completionRatePct === undefined
        ? "—"
        : `${fmtPct(dc.completionRatePct)} <span class="admin-kpi-unit">completion</span>`;

    const heatLevel = (cnt) => {
      if (!cnt || cnt <= 0) return 0;
      const ratio = cnt / peakMax;
      if (ratio >= 0.75) return 4;
      if (ratio >= 0.45) return 3;
      if (ratio >= 0.2) return 2;
      return 1;
    };

    const peakSummaryText = peakSlot
      ? `Peak window: ${peakSlot.day} ${String(peakSlot.hour).padStart(2, "0")}:00 UTC (${fmtNum(peakSlot.count)} ${peakSlot.count === 1 ? "room" : "rooms"})`
      : "Peak window: — (no room starts recorded in this window yet)";

    return `
      <section class="admin-insights-section" aria-label="Audience, Retention and Connection Insights">
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Audience, Retention &amp; Connection Insights</h2>
              <p class="admin-panel-sub">Privacy-safe device mix, coarse regions, peak hours, retention &amp; SSE reliability (${windowLabel}, UTC)</p>
            </div>
            <div class="admin-chart-controls">
              <div class="admin-seg" role="group" aria-label="Insights date range">
                <button type="button" class="admin-seg-btn ${is7d ? "active" : ""}" data-insights-range="7" aria-pressed="${is7d ? "true" : "false"}">7d</button>
                <button type="button" class="admin-seg-btn ${!is7d ? "active" : ""}" data-insights-range="30" aria-pressed="${!is7d ? "true" : "false"}">30d</button>
              </div>
            </div>
          </div>

          <div class="admin-kpi-grid">
            <div class="admin-kpi-card">
              <div class="admin-kpi-label">Returning Devices</div>
              <div class="admin-kpi-val">${fmtPct(ret.returningDevicePct)}</div>
              <div class="admin-kpi-sub">${fmtNum(ret.returningDevices)} / ${fmtNum(ret.uniqueDevices)} active on 2+ days</div>
            </div>
            <div class="admin-kpi-card">
              <div class="admin-kpi-label">Repeat Hosts</div>
              <div class="admin-kpi-val">${fmtPct(ret.repeatHostPct)}</div>
              <div class="admin-kpi-sub">${fmtNum(ret.repeatHosts)} / ${fmtNum(ret.uniqueHosts)} hosts active on 2+ days</div>
            </div>
            <div class="admin-kpi-card">
              <div class="admin-kpi-label">SSE Reconnect Rate</div>
              <div class="admin-kpi-val">${sseRateHtml}</div>
              <div class="admin-kpi-sub">${fmtNum(sse.reconnects)} reconnects across ${fmtNum(sse.rooms)} rooms</div>
            </div>
            <div class="admin-kpi-card">
              <div class="admin-kpi-label">Daily Challenge</div>
              <div class="admin-kpi-val">${dcCompletionHtml}</div>
              <div class="admin-kpi-sub">${fmtNum(dc.started)} started · ${fmtNum(dc.completed)} completed · ${fmtNum(dc.toMultiplayer)} → multiplayer</div>
            </div>
          </div>
        </div>

        <div class="admin-two-col">
          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Device &amp; Screen Mix</h2>
                <p class="admin-panel-sub">${fmtNum(devMix.totalEvents)} visits &amp; room joins (${windowLabel}, UTC)</p>
              </div>
            </div>
            <div class="admin-cap-list">
              ${devBuckets
                .map((b) => {
                  const pct =
                    b.sharePct === null || b.sharePct === undefined
                      ? 0
                      : Math.min(100, Math.max(b.total > 0 ? 3 : 0, Math.round(Number(b.sharePct))));
                  return `
                    <div class="admin-cap-row">
                      <div class="admin-cap-head">
                        <span><strong>${esc(b.label)}</strong></span>
                        <span><strong>${fmtNum(b.total)}</strong> <span class="admin-muted">(${fmtPct(b.sharePct)} · ${fmtNum(b.visits)} visits / ${fmtNum(b.joins)} joins)</span></span>
                      </div>
                      <div class="admin-cap-bar"><div style="width:${pct}%"></div></div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </div>

          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Top Landing Paths &amp; Daily Challenge</h2>
                <p class="admin-panel-sub">Coarse paths only — room codes &amp; query strings stripped (${windowLabel}, UTC)</p>
              </div>
            </div>
            ${
              landingRows.length === 0
                ? `<div class="admin-empty">No landing path visits recorded in this window yet.</div>`
                : `<div class="admin-table-wrap">
                     <table class="admin-table admin-insights-table">
                       <thead>
                         <tr>
                           <th>Path</th>
                           <th>Visits</th>
                           <th>Share</th>
                         </tr>
                       </thead>
                       <tbody>
                         ${landingRows
                           .map(
                             (row) => `
                           <tr>
                             <td><code class="admin-path-code">${esc(row.path)}</code></td>
                             <td><strong>${fmtNum(row.visits)}</strong></td>
                             <td>${fmtPct(row.sharePct)}</td>
                           </tr>
                         `
                           )
                           .join("")}
                       </tbody>
                     </table>
                   </div>`
            }
            <div class="admin-daily-funnel" aria-label="Daily Challenge funnel">
              <div class="admin-daily-funnel-title">Daily Challenge Funnel</div>
              <div class="admin-daily-steps">
                <div class="admin-daily-step">
                  <span class="admin-daily-step-lbl">Started</span>
                  <strong class="admin-daily-step-val">${fmtNum(dc.started)}</strong>
                  <span class="admin-muted">Prompt 1 answered</span>
                </div>
                <div class="admin-daily-arrow" aria-hidden="true">→</div>
                <div class="admin-daily-step">
                  <span class="admin-daily-step-lbl">Completed</span>
                  <strong class="admin-daily-step-val">${fmtNum(dc.completed)}</strong>
                  <span class="admin-muted">${fmtPct(dc.completionRatePct)} of started</span>
                </div>
                <div class="admin-daily-arrow" aria-hidden="true">→</div>
                <div class="admin-daily-step">
                  <span class="admin-daily-step-lbl">Multiplayer Room</span>
                  <strong class="admin-daily-step-val">${fmtNum(dc.toMultiplayer)}</strong>
                  <span class="admin-muted">${fmtPct(dc.toMultiplayerFromStartedPct)} of started</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="admin-two-col">
          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Languages</h2>
                <p class="admin-panel-sub">Daily device totals; buckets below 5 devices on a day are rolled into Other before combining.</p>
              </div>
            </div>
            ${renderPrivacyBucketBars(win.languages, "No language signals recorded in this window yet.")}
          </div>

          <div class="admin-panel">
            <div class="admin-panel-head">
              <div>
                <h2>Time-Zone Regions</h2>
                <p class="admin-panel-sub">Daily device totals; buckets below 5 devices on a day are rolled into Other before combining.</p>
              </div>
            </div>
            ${renderPrivacyBucketBars(win.timeZoneRegions, "No time-zone region signals recorded in this window yet.")}
          </div>
        </div>

        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Peak Play Hours (UTC)</h2>
              <p class="admin-panel-sub">${esc(peakSummaryText)}</p>
            </div>
          </div>
          <div class="admin-table-wrap">
            <table class="admin-heatmap-table" aria-label="Peak play hours by day of week and UTC hour">
              <thead>
                <tr>
                  <th scope="col">Day</th>
                  ${Array.from({ length: 24 }, (_, hr) => `<th scope="col">${String(hr).padStart(2, "0")}</th>`).join("")}
                  <th scope="col">Total</th>
                </tr>
              </thead>
              <tbody>
                ${peakDays
                  .map((dayRow) => {
                    const hours = Array.isArray(dayRow.hours) ? dayRow.hours : [];
                    return `
                      <tr>
                        <th scope="row" class="admin-heatmap-day">${esc(dayRow.day)}</th>
                        ${Array.from({ length: 24 }, (_, hr) => {
                          const cnt = Number(hours[hr] || 0);
                          const lvl = heatLevel(cnt);
                          const label = `${dayRow.day} ${String(hr).padStart(2, "0")}:00 UTC — ${cnt} ${cnt === 1 ? "room" : "rooms"}`;
                          return `<td class="admin-heat-cell is-lvl-${lvl}" title="${esc(label)}" aria-label="${esc(label)}">${cnt > 0 ? fmtNum(cnt) : ""}</td>`;
                        }).join("")}
                        <td class="admin-heatmap-total"><strong>${fmtNum(dayRow.total)}</strong></td>
                      </tr>
                    `;
                  })
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    `;
  }

  const ROOM_WINDOWS = [
    { key: "now", label: "Active now", seconds: 900, empty: "Nobody is playing right now.", fits: (r) => r.activeNow },
    { key: "30m", label: "Last 30 min", seconds: 1800, empty: "No room was active in the last 30 minutes.", fits: (r) => r.idleSeconds <= 1800 },
    { key: "1h", label: "Last hour", seconds: 3600, empty: "No room was active in the last hour.", fits: (r) => r.idleSeconds <= 3600 },
  ];

  const leftWithin = (r, seconds) => (r.leftSecondsAgo || []).filter((ago) => ago <= seconds).length;

  // Real rooms by time, most recent first. Test rooms stay apart.
  function sortLiveRooms(rooms) {
    const byTime = [...rooms].sort((a, b) => a.idleSeconds - b.idleSeconds);
    const real = byTime.filter((r) => !r.isTest);
    const windows = ROOM_WINDOWS.map((w) => {
      const list = real.filter(w.fits);
      const count = (r) => (w.key === "now" ? r.connectedCount : r.playerCount + leftWithin(r, w.seconds));
      return { ...w, rooms: list, players: list.reduce((sum, r) => sum + count(r), 0) };
    });
    return {
      real,
      windows,
      test: byTime.filter((r) => r.isTest),
      playing: windows[0].rooms.filter((r) => !["lobby", "finished"].includes(r.phase)).length,
    };
  }

  function renderRoomTable(rooms, seconds = 3600) {
    return `
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>Room</th>
              <th>Game</th>
              <th>Phase</th>
              <th>Round</th>
              <th>Players</th>
              <th>Connections</th>
              <th>Last Activity</th>
            </tr>
          </thead>
          <tbody>
            ${rooms
              .map(
                (r) => `
              <tr>
                <td><code class="admin-room-code">${esc(r.code)}</code>${r.isTest ? ` <span class="admin-muted">test</span>` : ""}</td>
                <td><span class="admin-game-cell">${esc(r.gameIcon)} <strong>${esc(r.gameTitle)}</strong></span></td>
                <td><span class="admin-phase-pill phase-${esc(r.phase)}">${esc(r.phase)}</span></td>
                <td>${r.round > 0 ? `#${r.round}` : "—"}</td>
                <td><strong>${r.playerCount}</strong> / ${r.maxPlayers} <span class="admin-muted">(${r.connectedCount} connected${leftWithin(r, seconds) ? ` · ${leftWithin(r, seconds)} left` : ""})</span></td>
                <td>${r.sseCount}</td>
                <td class="admin-muted">${esc(fmtIdle(r.idleSeconds))}</td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
  }

  function renderRoomFold(key, label, rooms) {
    if (!rooms.length) return "";
    return `
      <details class="admin-party-daily" data-room-fold="${key}" data-version-ids="rooms-${key}" ${adminState.openVersionIds[`rooms-${key}`] ? "open" : ""}>
        <summary>${label}</summary>
        ${renderRoomTable(rooms)}
      </details>`;
  }

  function renderLiveRoomsPanel(live) {
    const shown = live.windows.find((w) => w.key === adminState.roomWindow) || live.windows[0];
    const rest = live.real.filter((r) => !shown.rooms.includes(r));
    const tests = live.test.filter((r) => r.idleSeconds <= shown.seconds);
    const plural = (n, word) => `${fmtNum(n)} ${word}${n === 1 ? "" : "s"}`;
    return `
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Rooms</h2>
              <p class="admin-panel-sub">Active now: a player is connected and something happened in the last 15 minutes. The other times also show rooms that everybody left.</p>
            </div>
            <span class="${live.playing ? "admin-active-deploy-pill" : "admin-safe-deploy-pill"}">${
              live.playing ? `● ${plural(live.playing, "game")} in progress` : "✓ No games in progress"
            }</span>
          </div>
          <div class="admin-chart-controls">
            <div class="admin-seg" role="group" aria-label="Show rooms by last activity">
              ${live.windows
                .map(
                  (w) =>
                    `<button type="button" class="admin-seg-btn ${w === shown ? "active" : ""}" data-room-window="${w.key}" aria-pressed="${w === shown}">${w.label} (${w.rooms.length})</button>`
                )
                .join("")}
            </div>
          </div>
          ${shown.rooms.length ? renderRoomTable(shown.rooms, shown.seconds) : `<div class="admin-empty">${shown.empty}</div>`}
          ${renderRoomFold("idle", `${plural(rest.length, "other room")} ${shown.key === "now" ? "not active now" : "idle for longer"}`, rest)}
          ${renderRoomFold("test", `${plural(tests.length, "test room")} in this time, ${fmtNum(live.test.length)} in all`, tests)}
        </div>`;
  }

  function renderDashboard() {
    const hasOverview = Boolean(adminState.data);
    const d = adminState.data || {};
    const h = d.health || {};
    const s = d.summary || {};
    const lim = d.limits || {};
    const dep = d.deployment || {};
    const live = sortLiveRooms(d.liveRooms || []);
    const games = sortGames(d.games || []);
    const fb = d.feedback || {};
    const maxPlays = Math.max(1, ...games.map((g) => Number(g.plays || 0)));
    const updatedStr = d.generatedAt ? new Date(d.generatedAt).toLocaleTimeString() : "";
    const currentRev = h.revision || "local";
    const gitRef = dep.gitRef || h.gitRef || "";
    const gitSha = dep.gitSha || h.gitSha || "";
    const shortSha = gitSha ? gitSha.slice(0, 7) : "";
    const openPrs = Array.isArray(dep.openPrs) ? dep.openPrs : [];
    const mergedPrs = Array.isArray(dep.mergedPrs) ? dep.mergedPrs : [];
    const openIssues = Array.isArray(fb.issues) ? fb.issues : Array.isArray(fb.recent) ? fb.recent : [];
    const closedIssues = Array.isArray(fb.closedIssues) ? fb.closedIssues : [];
    const rejectedIssues = Array.isArray(fb.rejectedIssues) ? fb.rejectedIssues : [];
    // "1a2b3c4" on one side can be the full commit id on the other.
    const sameVersion = (a, b) => Boolean(a && b) && (a.startsWith(b) || b.startsWith(a));
    const stagingSha = dep.stagingGitSha || "";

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

    const issueNumbersForPr = (pr) => {
      const linked = Array.isArray(pr?.linkedIssueNumbers) ? pr.linkedIssueNumbers.map(Number).filter((n) => n > 0) : [];
      if (linked.length > 0) return linked;
      return Number(pr?.linkedIssueNumber || 0) > 0 ? [Number(pr.linkedIssueNumber)] : [];
    };

    const prByIssueNum = new Map();
    openPrs.forEach((pr) => {
      issueNumbersForPr(pr).forEach((num) => {
        if (!prByIssueNum.has(num)) prByIssueNum.set(num, pr);
      });
    });

    const pipelineRows = [];
    const prNumsInRows = new Set();
    const pendingIssues = [];

    openIssues.forEach((issue) => {
      const num = Number(issue.number || 0);
      const pr = num > 0 ? prByIssueNum.get(num) || null : null;
      const isPrio = Boolean(issue.isPrioritized || issue.priority);
      if (isPrio || pr || issue.claim?.owner) {
        // One row for each issue: a PR that fixes several is on several rows.
        pipelineRows.push({ issue, pr });
        if (pr) prNumsInRows.add(Number(pr.number));
      } else {
        pendingIssues.push(issue);
      }
    });

    const closedByNum = new Map();
    closedIssues.forEach((ci) => {
      if (Number(ci.number || 0) > 0) closedByNum.set(Number(ci.number), ci);
    });
    const closedIssuesForPr = (pr) => issueNumbersForPr(pr).filter((n) => closedByNum.has(n)).map((n) => closedByNum.get(n));

    // Merging closes the issue, but the work is only done once a version that has it is live.
    const isWaitingForLive = (pr) => pr.live === false;
    // The approval counts too, so that it can still be found when Staging does not answer.
    const isInRelease = (pr) => isWaitingForLive(pr) && (pr.onStaging || ["ready", "publishing"].includes(pr.release?.state));
    mergedPrs.filter(isWaitingForLive).forEach((pr) => {
      const issues = closedIssuesForPr(pr);
      (issues.length ? issues : [{ title: pr.title }]).forEach((issue) => pipelineRows.push({ issue, pr, stage: "merged" }));
    });

    // Work is tracked by issue, so a PR without an open issue is a mistake to fix, not a row.
    const orphanPrs = openPrs.filter((pr) => !prNumsInRows.has(Number(pr.number)));

    const stageOf = (row) => {
      if (row.stage === "merged") return "merged";
      if (row.pr) return "pr";
      if (row.issue?.claim?.owner) return "claimed";
      return "prioritized";
    };

    const stageRank = { merged: -1, pr: 0, claimed: 1, prioritized: 2 };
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
      merged: pipelineRows.filter((r) => r.stage === "merged").length,
      claimed: pipelineRows.filter((r) => r.stage === "claimed").length,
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
    const pairedClosedNums = new Set();
    const doneItems = [];

    mergedPrs.forEach((pr) => {
      const [linkedIssue = null, ...otherIssues] = closedIssuesForPr(pr);
      issueNumbersForPr(pr).forEach((n) => pairedClosedNums.add(n));
      if (isWaitingForLive(pr)) return;
      doneItems.push({
        issue: linkedIssue,
        otherIssues,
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
                     <button type="button" class="btn btn-teal btn-xs" data-set-issue-priority="${esc(num)}" data-priority-val="prioritized">Prioritize</button>
                     <button type="button" class="btn btn-ghost btn-xs admin-reject-btn" data-open-reject="${esc(num)}">Reject</button>`
                : num > 0
                ? `<a class="btn btn-ghost btn-xs" href="${esc(issue.url)}" target="_blank" rel="noopener">Prioritize on GitHub ↗</a>`
                : `<span class="admin-muted">Local only</span>`
            }
          </div>
          ${
            canLabel && adminState.rejectingNum === num && !isRowBusy
              ? `<form class="admin-reject-form" data-reject-form="${esc(num)}">
                   <label for="reject-reason-${esc(num)}">Why is #${esc(num)} rejected? <strong>This reason will be visible on GitHub.</strong></label>
                   <textarea id="reject-reason-${esc(num)}" class="admin-reject-reason" rows="3" maxlength="1000" required data-reject-reason>${esc(adminState.rejectReason)}</textarea>
                   <div class="admin-reject-actions">
                     <button type="submit" class="btn btn-xs admin-reject-confirm">Reject and close</button>
                     <button type="button" class="btn btn-ghost btn-xs" data-cancel-reject>Cancel</button>
                   </div>
                 </form>`
              : ""
          }
        </div>
      `;
    };

    const renderStageStepper = (stage) => {
      const steps = [
        { idx: 1, key: "prioritized", label: "Prioritized" },
        { idx: 2, key: "claimed", label: "Claimed" },
        { idx: 3, key: "pr", label: "PR" },
        { idx: 4, key: "merged", label: "Merged" },
      ];
      const stepIdx = steps.find((st) => st.key === stage)?.idx || 1;
      return `
        <div class="admin-stepper" aria-label="Stage: ${esc(steps[stepIdx - 1].label)}">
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

    const renderClaimChip = (issue) => {
      const claim = issue?.claim || {};
      if (!claim.owner) return "";
      return `<span class="admin-meta-chip" title="Who is working on this issue">🙋 ${esc(claim.label || claim.owner)}${claim.paused ? " · paused" : ""}</span>`;
    };

    const renderOrphanPrs = () =>
      orphanPrs.length === 0
        ? ""
        : `<div class="admin-release-alert" role="status">
             <div>
               <strong>${orphanPrs.length} PR${orphanPrs.length === 1 ? "" : "s"} without an open issue.</strong>
               ${orphanPrs.length === 1 ? "It is" : "They are"} not merged until the description links a claimed issue.
               <ul>${orphanPrs
                 .map(
                   (pr) =>
                     `<li><a href="${esc(pr.url)}" target="_blank" rel="noopener">PR #${esc(pr.number)}</a> ${esc(pr.title)}</li>`
                 )
                 .join("")}</ul>
             </div>
           </div>`;
    // Opens with a tap or the keyboard, unlike a title tooltip.
    const renderVersionIds = (env, ...ids) => `
      <details class="admin-env-ids" data-version-ids="${env}" ${adminState.openVersionIds[env] ? "open" : ""}>
        <summary>Version details</summary>
        ${ids
          .filter(([, value]) => value)
          .map(([name, value]) => `<div>${esc(name)} <code>${esc(value)}</code></div>`)
          .join("")}
      </details>`;

    const releaseLabels = {
      queued: "Queued",
      testing: "Testing on Staging",
      failed: "Failed on Staging",
      ready: "Ready to approve",
      publishing: "Publish is running",
      "not-released": "Not released",
    };
    // Admin approves the whole release once, so its state is in the Staging card and not on each PR.
    const renderReleaseState = (pr) => {
      if (isInRelease(pr)) return `<span class="admin-meta-chip">On Staging</span>`;
      const { state = "", url = "" } = pr.release || {};
      const label = releaseLabels[state];
      if (!label) return `<span class="admin-meta-chip">Merged, not live yet</span>`;
      return `<a class="admin-meta-chip admin-release-state is-${state}" href="${esc(url)}" target="_blank" rel="noopener">${label} ↗</a>`;
    };

    // The Staging tester's result for each issue a PR fixes, for the version on Staging.
    const renderStagingChecks = (pr) =>
      (pr.linkedIssueNumbers || [])
        .map((number) => {
          const check = (dep.stagingChecks || {})[number];
          return check
            ? `<a class="admin-meta-chip admin-release-state is-check-${check.result.replace(/\s+/g, "-")}" href="${esc(check.url)}" target="_blank" rel="noopener">#${esc(number)} ${esc(check.result)} ↗</a>`
            : `<span class="admin-meta-chip">#${esc(number)} no result yet</span>`;
        })
        .join(" ");

    // The tester writes short lists with **bold** and `code`. Everything else is shown as plain text.
    const renderReportText = (text) =>
      String(text || "")
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => {
          const item = /^[-*] /.test(line);
          const html = esc(item ? line.slice(2) : line)
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/`(.+?)`/g, "<code>$1</code>");
          return `<p class="${item ? "is-item" : ""}">${html}</p>`;
        })
        .join("");

    const renderStagingReport = (prs) => {
      const numbers = [...new Set(prs.flatMap((pr) => issueNumbersForPr(pr)))];
      const checks = dep.stagingChecks || {};
      const found = numbers.filter((n) => checks[n]);
      if (!found.length) return `<p class="admin-env-sub">Staging report is not ready yet</p>`;
      const counts = ["fail", "not tested", "no app changes", "pass"]
        .map((result) => [found.filter((n) => checks[n].result === result).length, result])
        .concat([[numbers.length - found.length, "no result yet"]])
        .filter(([count]) => count > 0)
        .map(([count, result]) => `${count} ${result}`)
        .join(", ");
      const titleOf = (n) => closedByNum.get(n)?.title || prs.find((pr) => issueNumbersForPr(pr).includes(n)).title;
      return `
        <details class="admin-env-sub admin-env-ids admin-staging-report" data-version-ids="results" ${adminState.openVersionIds.results ? "open" : ""}>
          <summary><strong>Staging report</strong>: ${counts}</summary>
          ${numbers
            .map((n) => {
              const check = checks[n];
              return `
                <section>
                  <h3>#${esc(n)} ${esc(titleOf(n))}</h3>
                  ${
                    check
                      ? `<a class="admin-meta-chip admin-release-state is-check-${check.result.replace(/\s+/g, "-")}" href="${esc(check.url)}" target="_blank" rel="noopener">${esc(check.result)} ↗</a>
                         ${renderReportText(check.text)}`
                      : `<span class="admin-meta-chip">no result yet</span>`
                  }
                </section>`;
            })
            .join("")}
        </details>`;
    };

    const renderReportForm = () => {
      const saved = dep.stagingReportUrl || "";
      if (dep.stagingEvidenceUrl && !saved) return "";
      const busy = adminState.busyKey === "staging-report";
      return `
        <details class="admin-env-sub admin-env-ids" data-version-ids="report" ${adminState.openVersionIds.report ? "open" : ""}>
          <summary>${saved ? "Change the link to the screens" : "Add the link to the screens"}</summary>
          <form id="admin-staging-report-form" class="admin-invite-form" novalidate>
            <label class="field-label" for="admin-staging-report">Link to the tester's page with screens</label>
            <div class="admin-invite-form-row">
              <input id="admin-staging-report" class="text-input" type="url" inputmode="url" maxlength="300" placeholder="https://" value="${esc(adminState.stagingReportInput ?? saved)}" aria-describedby="admin-staging-report-help" data-staging-report />
              <button type="submit" class="btn btn-ghost" ${busy ? "disabled" : ""}>${busy ? "Saving..." : "Save"}</button>
            </div>
            <p id="admin-staging-report-help" class="admin-muted">Every release uses the same page. Only signed-in admins see this link. Leave it empty to remove it.</p>
          </form>
        </details>`;
    };

    const renderVersions = () => {
      const upToDate = sameVersion(stagingSha, gitSha);
      const stagedPrs = mergedPrs.filter(isInRelease);
      // The same state as in the list, so that nobody is asked to approve twice.
      const queuedPrs = mergedPrs.filter((pr) => isWaitingForLive(pr) && !isInRelease(pr));
      const paused = Boolean(dep.releasePaused);
      const otherSha = dep.waitingShaNotOnStaging || "";
      const releases = stagedPrs.map((pr) => pr.release).filter((release) => releaseLabels[release?.state]);
      const release = releases.find(({ state }) => state === "ready") || releases[0];
      const releaseLink = !release
        ? `<a class="btn btn-ghost btn-xs" href="${esc(dep.approvalUrl)}" target="_blank" rel="noopener">See releases on GitHub ↗</a>`
        : release.state === "ready"
        ? `<a class="btn btn-teal btn-xs" href="${esc(release.url)}" target="_blank" rel="noopener">Approve on GitHub ↗</a>`
        : `<a class="btn btn-ghost btn-xs" href="${esc(release.url)}" target="_blank" rel="noopener">${releaseLabels[release.state]} ↗</a>`;
      const updateLink =
        dep.updateUrl && release?.state !== "publishing" && (queuedPrs.length > 0 || paused || otherSha)
          ? `<a class="btn btn-ghost btn-xs" href="${esc(dep.updateUrl)}" target="_blank" rel="noopener">Update release ↗</a>`
          : "";
      // Prefer built-in per-SHA Staging evidence when available; keep stagingReportUrl for backwards compatibility.
      const evidenceUrl = dep.stagingEvidenceUrl || "";
      const reportUrl = evidenceUrl || dep.stagingReportUrl || "";
      const reportIsReady =
        Boolean(evidenceUrl) ||
        stagedPrs.some((pr) => (pr.linkedIssueNumbers || []).some((n) => (dep.stagingChecks || {})[n]));
      const reportLink =
        reportUrl && (release || evidenceUrl) && reportIsReady
          ? `<a class="btn btn-ghost btn-xs" href="${esc(reportUrl)}" target="_blank" rel="noopener">Screens ↗</a>`
          : "";
      // The release's own button comes before the queued PRs, so that it does not read as one of theirs.
      return `
        <div class="admin-env-strip">
          <div class="admin-env-card ${stagingSha && !upToDate ? "is-active-stage" : ""}">
            <div class="admin-env-head">
              <div class="admin-env-eyebrow">1 · Staging</div>
              ${
                dep.stagingUrl
                  ? `<a class="admin-env-link" href="${esc(dep.stagingUrl)}" target="_blank" rel="noopener">Open Staging ↗</a>`
                  : ""
              }
            </div>
            <div class="admin-env-main">
              ${
                !stagingSha
                  ? `<span class="admin-prio-pill is-p1">${dep.stagingReachable ? "Version unknown" : "Staging unreachable"}</span>`
                  : upToDate
                  ? `<span class="admin-safe-deploy-pill">✓ Same version as Production</span>`
                  : release?.state === "ready"
                  ? `<strong>${releaseLabels.ready}</strong>`
                  : `<strong>This version is not live yet</strong>`
              }
            </div>
            ${
              otherSha
                ? `<p class="admin-env-warning"><strong>Don't approve yet.</strong> Staging shows <code>${esc(stagingSha.slice(0, 7))}</code>, but the request is for <code>${esc(otherSha.slice(0, 7))}</code>. If this stays after the running test ends, use Update release.</p>`
                : ""
            }
            ${
              stagedPrs.length > 0
                ? `<ul class="admin-env-prs" aria-label="PRs in this version">${stagedPrs
                    .map(
                      (pr) =>
                        `<li><a href="${esc(pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(pr.number)}</strong> ↗</a> <span>${esc(pr.title)}</span> ${renderStagingChecks(pr)}</li>`
                    )
                    .join("")}</ul>`
                : ""
            }
            ${
              stagingSha || release
                ? `<div class="admin-env-sub admin-env-sub-actions">
                     ${stagingSha ? renderVersionIds("staging", ["Commit", stagingSha.slice(0, 7)]) : ""}
                     ${upToDate ? "" : `<div class="admin-env-release-links">${reportLink}${releaseLink}</div>`}
                   </div>`
                : ""
            }
            ${stagingSha && !upToDate && stagedPrs.length > 0 ? renderStagingReport(stagedPrs) : ""}
            ${renderReportForm()}
            ${paused ? `<p class="admin-env-sub">No new version is cut until you update the release.</p>` : ""}
            ${
              queuedPrs.length > 0
                ? `<div class="admin-env-queued">
                   <p class="admin-env-sub">Queued for the next release</p>
                   <ul class="admin-env-prs" aria-label="Queued PRs">${queuedPrs
                     .map(
                       (pr) =>
                         `<li><a href="${esc(pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(pr.number)}</strong> ↗</a> <span>${esc(pr.title)}</span></li>`
                     )
                     .join("")}</ul>
                   </div>`
                : ""
            }
            ${
              updateLink ? `<div class="admin-env-sub admin-env-sub-actions">${updateLink}</div>` : ""
            }
          </div>

          <div class="admin-env-arrow" aria-hidden="true">→</div>

          <div class="admin-env-card">
            <div class="admin-env-head">
              <div class="admin-env-eyebrow">2 · Production</div>
              <span class="admin-live-pill ${h.draining ? "is-draining" : ""}">
                <span class="admin-live-dot"></span>
                ${h.draining ? "Draining" : "Live"}
              </span>
            </div>
            <div class="admin-env-main"><strong>What players use now</strong></div>
            <div class="admin-env-sub">${renderVersionIds("production", ["Commit", shortSha], ["Revision", currentRev])}</div>
          </div>
        </div>
      `;
    };

    const renderReleasesView = () => `
        ${renderVersions()}

        <!-- Level 1: New Issues (Top of Page for Triage / Prioritization) -->
        <div class="admin-panel ${newIssues.length === 0 ? "admin-panel-compact" : ""}">
          <div class="admin-panel-head">
            <div>
              <h2>New Issues <span class="admin-count-pill ${newIssues.length > 0 ? "is-accent" : ""}">${newIssues.length}</span></h2>
              <p class="admin-panel-sub">${
                newIssues.length > 0
                  ? "Recent unprioritized requests (last 7 days) — prioritize them so a team can start."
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

        <!-- Level 2: Work in Progress (Prioritized Issues + PRs) -->
        <div class="admin-panel">
          <div class="admin-panel-head">
            <div>
              <h2>Work in Progress <span class="admin-count-pill">${pipelineRows.length}</span></h2>
              <p class="admin-panel-sub">Every issue being worked on: who claimed it, and its PR. Merged work goes to Staging in the next release and stays here until it is live.</p>
            </div>
            ${
              pipelineRows.length > 0
                ? `<div class="admin-filter-pills" role="group" aria-label="Filter pipeline by stage">
                     <button type="button" class="admin-filter-pill ${activeFilter === "all" ? "is-active" : ""}" data-pipeline-filter="all">All (${stageCounts.all})</button>
                     ${stageCounts.merged > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "merged" ? "is-active" : ""}" data-pipeline-filter="merged">Not live yet (${stageCounts.merged})</button>` : ""}
                     ${stageCounts.pr > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "pr" ? "is-active" : ""}" data-pipeline-filter="pr">PR Open (${stageCounts.pr})</button>` : ""}
                     ${stageCounts.claimed > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "claimed" ? "is-active" : ""}" data-pipeline-filter="claimed">Claimed (${stageCounts.claimed})</button>` : ""}
                     ${stageCounts.prioritized > 0 ? `<button type="button" class="admin-filter-pill ${activeFilter === "prioritized" ? "is-active" : ""}" data-pipeline-filter="prioritized">Prioritized (${stageCounts.prioritized})</button>` : ""}
                   </div>`
                : ""
            }
          </div>
          ${renderOrphanPrs()}

          ${
            visiblePipelineRows.length === 0
              ? `<div class="admin-empty">Nothing in progress. Prioritize a new or older issue so a team can claim it.</div>`
              : `<div class="admin-table-wrap">
                   <table class="admin-table admin-releases-table">
                     <thead>
                       <tr>
                         <th>Issue / Change</th>
                         <th>Priority</th>
                         <th>Stage &amp; PR</th>
                       </tr>
                     </thead>
                     <tbody>
                       ${visiblePipelineRows
                         .map(({ issue, pr, stage }) => {
                           const isMerged = stage === "merged";
                           const isIssueRework = (it) =>
                             Boolean(
                               it?.needsRework ||
                                 (it?.labels || []).some((l) => String(l).toLowerCase() === "needs-rework")
                             );
                           const needsRework = isIssueRework(issue);

                           const renderIssueEntry = (it, fallbackSummary = "") => {
                             const itNum = Number(it?.number || 0);
                             const itRework = isIssueRework(it);
                             return `<div class="admin-rel-meta">
                                   ${
                                     itNum > 0
                                       ? `<a href="${esc(it.url)}" target="_blank" rel="noopener"><strong>#${esc(itNum)}</strong> ↗</a>`
                                       : isMerged
                                       ? ""
                                       : `<strong>Local</strong>`
                                   }
                                   ${isMerged && !it.kind ? "" : `<span class="admin-fb-kind ${it.kind === "bug" ? "is-bug" : "is-feat"}">${it.kind === "bug" ? "🐞 Bug" : "✨ Idea"}</span>`}
                                   ${itRework && !pr ? `<span class="admin-prio-pill is-rework">🔁 Rework requested</span>` : ""}
                                   ${it.game ? `<span class="admin-meta-chip">${esc(it.game)}</span>` : ""}
                                   ${renderClaimChip(it)}
                                   ${isMerged ? "" : `<span class="admin-muted">👍 ${esc(it.votes || 1)}</span>`}
                                 </div>
                                 <div class="admin-rel-title">${esc(it.title)}</div>
                                 ${
                                   it.summary || fallbackSummary
                                     ? `<div class="admin-rel-summary">${esc(it.summary || fallbackSummary)}</div>`
                                     : ""
                                 }`;
                           };

                           const renderIssuePriority = (it) => {
                             if (!it) return `<span class="admin-muted">—</span>`;
                             const itNum = Number(it.number || 0);
                             const prio = String(it.priority || "");
                             const isPrio = Boolean(it.isPrioritized || prio);
                             const canLabel = Boolean(fb.githubConfigured) && itNum > 0 && !isMerged;
                             const isIssueBusy = itNum > 0 && adminState.busyKey === `issue-${itNum}`;
                             if (canLabel) {
                               return isIssueBusy
                                 ? `<span class="admin-muted">Saving…</span>`
                                 : `<div class="admin-prio-seg" role="group" aria-label="Priority for issue #${esc(itNum)}">
                                      <button type="button" class="admin-prio-opt ${prio === "P0" ? "is-p0-active" : ""}" data-set-issue-priority="${esc(itNum)}" data-priority-val="P0">P0</button>
                                      <button type="button" class="admin-prio-opt ${prio === "P1" ? "is-p1-active" : ""}" data-set-issue-priority="${esc(itNum)}" data-priority-val="P1">P1</button>
                                      <button type="button" class="admin-prio-opt ${prio.toLowerCase() === "prioritized" ? "is-prio-active" : ""}" data-set-issue-priority="${esc(itNum)}" data-priority-val="prioritized" title="Prioritized">✓</button>
                                      ${
                                        isPrio
                                          ? `<button type="button" class="admin-prio-opt admin-prio-clear" data-set-issue-priority="${esc(itNum)}" data-priority-val="" title="Remove priority">×</button>`
                                          : ""
                                      }
                                    </div>`;
                             }
                             return `<div class="admin-rel-cell-stack">
                                  ${
                                    prio === "P0"
                                      ? `<span class="admin-prio-pill is-p0">🔥 P0</span>`
                                      : prio === "P1"
                                      ? `<span class="admin-prio-pill is-p1">⚡ P1</span>`
                                      : isPrio
                                      ? `<span class="admin-safe-deploy-pill">✓ Prioritized</span>`
                                      : isMerged
                                      ? `<span class="admin-muted">—</span>`
                                      : `<span class="admin-meta-chip">Unlabeled</span>`
                                  }
                                  ${itNum > 0 && !isMerged ? `<a class="admin-muted-link" href="${esc(it.url)}" target="_blank" rel="noopener">Edit on GitHub ↗</a>` : ""}
                                </div>`;
                           };

                           const itemCell = renderIssueEntry(issue, pr?.summary || "");
                           const prioCell = renderIssuePriority(issue);

                           const stageCell = `
                             <div class="admin-rel-cell-stack">
                               ${renderStageStepper(stage)}
                               ${
                                 pr
                                   ? `<div class="admin-rel-pr-line">
                                        <a href="${esc(pr.url)}" target="_blank" rel="noopener"><strong>PR #${esc(pr.number)}</strong> ↗</a>
                                        ${isMerged ? renderReleaseState(pr) : pr.draft ? `<span class="admin-meta-chip">Draft</span>` : `<span class="admin-meta-chip">Ready</span>`}
                                        ${needsRework && !isMerged ? `<span class="admin-meta-chip">🔁 Rework PR</span>` : ""}
                                        ${pr.branch ? `<code class="admin-branch-code">${esc(pr.branch)}</code>` : ""}
                                      </div>`
                                   : `<span class="admin-muted">${
                                       issue.claim?.paused
                                         ? `Paused. ${esc(issue.claim.label)} will come back to it`
                                         : issue.claim?.owner
                                         ? `${esc(issue.claim.label)} is working on it`
                                         : needsRework
                                         ? "Sent back, waiting for a team"
                                         : "Waiting for a team to claim it"
                                     }</span>`
                               }
                             </div>
                           `;

                           return `
                             <tr>
                               <td class="admin-rel-req-col">${itemCell}</td>
                               <td>${prioCell}</td>
                               <td>${stageCell}</td>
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

        <!-- Level 4: Rejected Issues (Collapsed by Default) -->
        <div class="admin-panel admin-collapsible ${adminState.rejectedExpanded ? "is-open" : ""}">
          <button type="button" id="btn-toggle-rejected" class="admin-collapse-trigger" aria-expanded="${adminState.rejectedExpanded}">
            <div class="admin-collapse-title-wrap">
              <span class="admin-collapse-chevron" aria-hidden="true">${adminState.rejectedExpanded ? "▾" : "▸"}</span>
              <div>
                <h2>Rejected Issues <span class="admin-count-pill">${rejectedIssues.length}</span></h2>
                <p class="admin-panel-sub">Closed as not planned, with the reason posted on GitHub.</p>
              </div>
            </div>
            <span class="admin-collapse-hint">${adminState.rejectedExpanded ? "Hide" : "Expand"}</span>
          </button>
          ${
            adminState.rejectedExpanded
              ? `<div class="admin-collapse-body">
                   ${
                     rejectedIssues.length === 0
                       ? `<div class="admin-empty">No issue was rejected.</div>`
                       : `<div class="admin-done-list">
                            ${rejectedIssues
                              .map((issue) => {
                                const num = Number(issue.number || 0);
                                const busy = adminState.busyKey === `issue-${num}`;
                                const isBug = issue.kind === "bug";
                                return `
                                  <div class="admin-done-row">
                                    <div class="admin-done-main">
                                      <div class="admin-rel-meta">
                                        <span class="admin-rejected-pill">✕ Rejected</span>
                                        <a href="${esc(issue.url)}" target="_blank" rel="noopener"><strong>#${esc(num)}</strong> ↗</a>
                                        <span class="admin-fb-kind ${isBug ? "is-bug" : "is-feat"}">${isBug ? "Bug" : "Idea"}</span>
                                        <span class="admin-muted">${esc(fmtDoneDate(issue.closedAt || issue.updatedAt))}</span>
                                      </div>
                                      <div class="admin-done-title">${esc(issue.title)}</div>
                                      <div class="admin-rel-summary">Reason: ${esc(issue.rejectReason || "see the issue on GitHub")}</div>
                                    </div>
                                    <div class="admin-done-link">
                                      ${busy ? `<span class="admin-muted">Saving…</span>` : `<button type="button" class="btn btn-ghost btn-xs" data-reopen-issue="${esc(num)}">Reopen</button>`}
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

        <!-- Level 5: Done Requests (Bottom of Page, Collapsed by Default) -->
        <div class="admin-panel admin-collapsible admin-done-panel ${adminState.doneExpanded ? "is-open" : ""}">
          <button type="button" id="btn-toggle-done" class="admin-collapse-trigger" aria-expanded="${adminState.doneExpanded}">
            <div class="admin-collapse-title-wrap">
              <span class="admin-collapse-chevron" aria-hidden="true">${adminState.doneExpanded ? "▾" : "▸"}</span>
              <div>
                <h2>Done Requests <span class="admin-count-pill">${doneItems.length}</span></h2>
                <p class="admin-panel-sub">Closed issues, and merged pull requests that are live.</p>
              </div>
            </div>
            <span class="admin-collapse-hint">${adminState.doneExpanded ? "Hide" : "Expand"}</span>
          </button>
          ${
            adminState.doneExpanded
              ? `<div class="admin-collapse-body">
                   ${
                     doneItems.length === 0
                       ? `<div class="admin-empty">Nothing is done yet.</div>`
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
                                            ? [item.issue, ...(item.otherIssues || [])]
                                                .map((i) => `<a href="${esc(i.url)}" target="_blank" rel="noopener"><strong>#${esc(i.number)}</strong></a>`)
                                                .join(" ")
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
              !isReleasesTab && hasOverview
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
                ? `Prioritize → Claim → PR → Staging → Your approval on GitHub → Production${updatedStr ? ` · Updated ${esc(updatedStr)}` : ""}`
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
              !isReleasesTab && hasOverview
                ? `<button id="btn-admin-recalc" class="btn btn-ghost btn-sm" title="Recompute daily Arcade Hub ranking now">🏆 Recalc Ranks</button>`
                : ""
            }
            <button type="button" id="btn-admin-logout" class="btn btn-ghost btn-sm" ${adminState.signingOut ? "disabled" : ""}>
              ${adminState.signingOut ? "Signing Out…" : "Sign Out"}
            </button>
          </div>
        </div>

        ${adminState.error ? `<div class="admin-alert-err" role="alert">${esc(adminState.error)}</div>` : ""}
        ${renderApproverCard(d.adminAccess)}

        ${!hasOverview
          ? (adminState.loading ? `<div class="admin-loading" role="status">Loading analytics...</div>` : "")
          : isReleasesTab ? renderReleasesView() : `
        ${d.testRoomsExcludedFrom ? `
          <p class="admin-analytics-note">
            Daily activity and growth figures exclude marked test rooms from <strong>${esc(d.testRoomsExcludedFrom)} UTC</strong>.
            Earlier dates and historical totals that include them may contain test activity.
          </p>
        ` : ""}
        <!-- KPI Cards -->
        <div class="admin-kpi-grid">
          <div class="admin-kpi-card is-highlight">
            <div class="admin-kpi-label">Live Right Now</div>
            <div class="admin-kpi-val">${fmtNum(live.windows[0].players)} <span class="admin-kpi-unit">players</span></div>
            <div class="admin-kpi-sub">Last 30 min: ${fmtNum(live.windows[1].players)} · Last hour: ${fmtNum(live.windows[2].players)}</div>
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
        ${renderLiveRoomsPanel(live)}

        <!-- Growth & Attribution Funnel -->
        ${renderGrowthFunnelPanel(d.growth)}

        <!-- Per-Game Funnel, Drop-off, Party Size & Game Switches -->
        ${renderPerGameFunnelSection(d.growth)}

        <!-- Where players are (approximate) -->
        ${renderPlacesPanel(d.places)}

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

        <!-- Audience, Retention & Connection Insights -->
        ${renderInsightsSection(d.insights)}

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
              ${renderCapRow("Open Rooms, With Test Rooms", h.activeRooms || 0, lim.maxRooms || 2000)}
              ${renderCapRow("Global Live SSE Connections", h.activeSse || 0, lim.maxSseGlobal || 3000)}
              <div class="admin-cap-kv"><span>Default / Hard Max Players per Room</span><strong>${lim.defaultMaxPlayers || 40} / ${lim.maxPlayersPerRoom || 50}</strong></div>
              <div class="admin-cap-kv"><span>Max SSE per Room</span><strong>${fmtNum(lim.maxSsePerRoom || 120)}</strong></div>
              <div class="admin-cap-kv"><span>Max SSE per Shared Wi-Fi IP</span><strong>${fmtNum(lim.maxSsePerIp || 200)}</strong></div>
              <div class="admin-cap-kv"><span>Active Revision</span><code>${esc(currentRev)}</code></div>
              ${
                gitRef || shortSha
                  ? `<div class="admin-cap-kv"><span>Deployed Ref / Commit</span><span>${gitRef ? `<code>${esc(gitRef)}</code>` : ""}${shortSha ? ` · <code>${esc(shortSha)}</code>` : ""}</span></div>`
                  : ""
              }
              ${
                dep.stagingUrl
                  ? `<div class="admin-cap-kv"><span>Staging Preview</span><a href="${esc(dep.stagingUrl)}" target="_blank" rel="noopener">Open Staging ↗</a></div>`
                  : ""
              }
            </div>
            ${renderHostSilentForm(d.hostSilent)}
          </div>
        </div>
        <!-- Admin Access (Collapsed by Default) -->
        ${renderAdminAccessPanel(d.adminAccess)}
        `}
      </section>
    `;
  }

  // Private browsing can refuse storage; the card then just shows again.
  function readLocal(key) {
    try {
      return window.localStorage?.getItem(key) || "";
    } catch {
      return "";
    }
  }

  // What an invited approver has to do next. GitHub, not this app, decides whether they can approve.
  function renderApproverCard(adminAccess) {
    const email = String(adminState.config?.user?.email || "").toLowerCase();
    const me = (adminAccess?.admins || []).find((a) => String(a.email || "").toLowerCase() === email);
    if (!email || !me?.githubLogin) return "";
    const repo = `https://github.com/${adminAccess.repo}`;
    const who = `<strong>@${esc(me.githubLogin)}</strong>`;
    const phone = "Turn on notifications in the GitHub mobile app, so you hear when a release waits.";
    const each = `When a release waits, try it on <a href="https://great-minds-staging-4tmq3f3fcq-uc.a.run.app" target="_blank" rel="noopener">Staging ↗</a>, then approve or reject it on <a href="${esc(repo)}/actions/workflows/publish.yml" target="_blank" rel="noopener">GitHub ↗</a>.`;
    const ready = me.approval === "ready";
    // Once ready it is only a reminder, so it can be put away. Unfinished steps always show.
    const dismissedKey = `chai_approver_ready_seen:${me.githubLogin.toLowerCase()}`;
    if (ready && readLocal(dismissedKey)) return "";
    const title = ready
      ? "You can approve releases"
      : me.approval === "waiting"
      ? "Finish setting up release approval"
      : "Release approval: GitHub did not answer, so your status is not known";
    const steps = ready
      ? [each, phone]
      : [
          `The owner adds your GitHub account ${who} to the project.`,
          `<a href="${esc(repo)}/invitations" target="_blank" rel="noopener">Accept the GitHub invitation ↗</a> while signed in as ${who}.`,
          "The owner then adds you as a release approver. This card changes when that is done.",
          phone,
          each,
        ];
    return `
      <div class="admin-panel admin-approver-card" role="status">
        <h2>${esc(title)}</h2>
        <ol>${steps.map((step) => `<li>${step}</li>`).join("")}</ol>
        ${ready ? `<button type="button" class="btn btn-ghost btn-sm" data-approver-seen="${esc(dismissedKey)}">Got it</button>` : ""}
      </div>
    `;
  }

  function renderAdminAccessPanel(adminAccess) {
    const admins = Array.isArray(adminAccess?.admins) ? adminAccess.admins : [];
    const pending = Array.isArray(adminAccess?.pendingInvites) ? adminAccess.pendingInvites : [];
    const adminCount = admins.length || 1;
    const pendingCount = pending.length;
    const summaryText = `${adminCount} ${adminCount === 1 ? "admin" : "admins"} · ${pendingCount} pending`;
    const isOpen = Boolean(adminState.adminAccessExpanded);
    const created = adminState.lastCreatedInvite;
    const busyCreate = adminState.busyKey === "admin-invite-create";
    const currentEmail = String(adminState.config?.user?.email || "").toLowerCase();
    const viewerIsOwner = admins.some((a) => a.isOwner && String(a.email || "").toLowerCase() === currentEmail);
    const repo = `https://github.com/${adminAccess?.repo || ""}`;
    const addLinks = `<a href="${esc(repo)}/settings/access" target="_blank" rel="noopener">add them to the project ↗</a>, and after they accept, <a href="${esc(repo)}/settings/environments" target="_blank" rel="noopener">add them as a reviewer of production ↗</a>`;
    const stale = viewerIsOwner ? adminAccess?.staleApprovers || [] : [];

    return `
      <div class="admin-panel admin-collapsible admin-access-panel ${isOpen ? "is-open" : ""}">
        <button type="button" id="btn-toggle-admin-access" class="admin-collapse-trigger" aria-expanded="${isOpen}">
          <div class="admin-collapse-title-wrap">
            <span class="admin-collapse-chevron" aria-hidden="true">${isOpen ? "▾" : "▸"}</span>
            <div>
              <h2>Admin Access <span class="admin-count-pill">${esc(summaryText)}</span></h2>
              <p class="admin-panel-sub">Invite teammates by email, copy invite links, or revoke access.</p>
            </div>
          </div>
          <span class="admin-collapse-hint">${isOpen ? "Hide" : "Expand"}</span>
        </button>
        ${
          isOpen
            ? `<div class="admin-collapse-body">
                 <form id="admin-invite-form" class="admin-invite-form">
                   <label class="field-label" for="admin-invite-email">Invite by email</label>
                   <div class="admin-invite-form-row">
                     <input
                       id="admin-invite-email"
                       class="text-input"
                       type="email"
                       placeholder="teammate@example.com"
                       autocomplete="off"
                       value="${esc(adminState.inviteEmailInput)}"
                       data-admin-invite-email
                       required
                     />
                     <button type="submit" class="btn btn-gold" ${busyCreate ? "disabled" : ""}>
                       ${busyCreate ? "Inviting..." : "Invite Admin"}
                     </button>
                   </div>
                   ${
                     viewerIsOwner
                       ? `<label class="field-label" for="admin-invite-github">GitHub username, only if they should approve releases</label>
                          <input id="admin-invite-github" class="text-input" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="40" value="${esc(adminState.inviteGithubInput)}" data-admin-invite-email />
                          <p class="admin-muted">Approving needs write access to the project on GitHub. For someone who is already an admin, enter their email and username here.</p>`
                       : ""
                   }
                 </form>
                 ${
                   stale.length
                     ? `<div class="admin-alert-err">GitHub still lets ${esc(stale.map((l) => `@${l}`).join(", "))} approve releases. <a href="${esc(repo)}/settings/environments" target="_blank" rel="noopener">Remove them as reviewer ↗</a> and <a href="${esc(repo)}/settings/access" target="_blank" rel="noopener">from the project ↗</a>.</div>`
                     : ""
                 }

                 ${
                   created && created.code
                     ? `<div class="admin-invite-created" role="status">
                          <div class="admin-invite-created-head">
                            <strong>Invite ready for ${esc(created.email)}</strong>
                            <span class="admin-muted">Expires in 7 days · single-use</span>
                          </div>
                          <div class="admin-invite-link-row">
                            <code class="admin-invite-link-text">${esc(buildInviteUrl(created.invitePath || `/admin?invite=${created.code}`))}</code>
                            <button type="button" class="btn btn-ghost btn-sm" data-copy-invite="${esc(created.code)}" data-copy-path="${esc(created.invitePath || `/admin?invite=${created.code}`)}">Copy Link</button>
                          </div>
                          ${created.githubLogin ? `<div>So that @${esc(created.githubLogin)} can approve: ${addLinks}.</div>` : ""}
                        </div>`
                     : ""
                 }

                 <div class="admin-access-section">
                   <h3 class="admin-access-subheading">Current Admins (${admins.length})</h3>
                   <div class="admin-access-list">
                     ${admins
                       .map((a) => {
                         const email = String(a.email || "").toLowerCase();
                         const isOwner = Boolean(a.isOwner);
                         const isSelf = email && email === currentEmail;
                         const isBusy = adminState.busyKey === `admin-remove-${email}`;
                         return `
                           <div class="admin-access-row">
                             <div class="admin-access-main">
                               <div class="admin-access-title-line">
                                 <strong>${esc(a.name || email)}</strong>
                                 ${isOwner ? `<span class="admin-owner-badge">Owner</span>` : ""}
                                 ${isSelf && !isOwner ? `<span class="admin-count-pill">You</span>` : ""}
                               </div>
                               <div class="admin-access-meta">${esc(email)}${!isOwner && a.grantedBy ? ` · Invited by ${esc(a.grantedBy)}` : ""}</div>
                               ${
                                 a.githubLogin
                                   ? `<div class="admin-access-meta">@${esc(a.githubLogin)} · ${
                                       a.approval === "ready"
                                         ? "Can approve releases"
                                         : a.approval === "waiting"
                                         ? `Cannot approve yet${viewerIsOwner ? `: ${addLinks}` : ""}`
                                         : "Approval status unknown"
                                     }</div>`
                                   : ""
                               }
                             </div>
                             <div class="admin-access-actions">
                               ${
                                 isOwner
                                   ? ""
                                   : `<button type="button" class="btn btn-ghost btn-xs" data-remove-admin="${esc(email)}" ${isBusy ? "disabled" : ""}>${isBusy ? "Removing..." : "Remove"}</button>`
                               }
                             </div>
                           </div>
                         `;
                       })
                       .join("")}
                   </div>
                 </div>

                 <div class="admin-access-section">
                   <h3 class="admin-access-subheading">Pending Invites (${pending.length})</h3>
                   ${
                     pending.length === 0
                       ? `<div class="admin-empty admin-access-empty">No pending invites.</div>`
                       : `<div class="admin-access-list">
                            ${pending
                              .map((inv) => {
                                const code = String(inv.code || "");
                                const isBusy = adminState.busyKey === `admin-revoke-${code}`;
                                return `
                                  <div class="admin-access-row">
                                    <div class="admin-access-main">
                                      <div class="admin-access-title-line">
                                        <strong>${esc(inv.email)}</strong>
                                        <code class="admin-room-code">${esc(code)}</code>
                                      </div>
                                      <div class="admin-access-meta">Invited by ${esc(inv.createdBy || "owner")} · ${esc(fmtExpiry(inv.expiresAt))}${inv.githubLogin ? ` · To approve releases as @${esc(inv.githubLogin)}` : ""}</div>
                                    </div>
                                    <div class="admin-access-actions">
                                      <button type="button" class="btn btn-ghost btn-xs" data-copy-invite="${esc(code)}" data-copy-path="${esc(inv.invitePath || `/admin?invite=${code}`)}">Copy Link</button>
                                      <button type="button" class="btn btn-ghost btn-xs" data-revoke-invite="${esc(code)}" data-revoke-email="${esc(inv.email)}" ${isBusy ? "disabled" : ""}>${isBusy ? "Revoking..." : "Revoke"}</button>
                                    </div>
                                  </div>
                                `;
                              })
                              .join("")}
                          </div>`
                   }
                 </div>
               </div>`
            : ""
        }
      </div>
    `;
  }

  function renderHostSilentForm(setting) {
    if (!setting) return "";
    const busy = adminState.busyKey === "host-silent";
    return `
      <form id="admin-host-silent-form" class="admin-invite-form admin-host-silent-form" novalidate>
        <label class="field-label" for="admin-host-silent">Replace a silent host after (seconds)</label>
        <div class="admin-invite-form-row">
          <input id="admin-host-silent" class="text-input" type="number" inputmode="numeric" min="${setting.min}" max="${setting.max}" step="1" value="${esc(adminState.hostSilentInput ?? setting.seconds)}" aria-describedby="admin-host-silent-help" data-host-silent />
          <button type="submit" class="btn btn-ghost" ${busy ? "disabled" : ""}>${busy ? "Saving..." : "Save"}</button>
        </div>
        <p id="admin-host-silent-help" class="admin-muted">${setting.min} to ${setting.max}, normally ${setting.default}. Applies to every room at once.</p>
      </form>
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
      adminState.inviteCode = "";
      adminState.inviteFromUrl = false;
      adminState.inviteMode = false;
      adminState.inviteEmail = "";
      adminState.config = { ...(adminState.config || {}), authenticated: true, user: res.data.user };
      window.ChaiAdminOnAuthChange?.(true);
      if (res.data?.overview) {
        adminState.data = res.data.overview;
        syncLastCreatedInvite(adminState.data);
        repaint();
      } else {
        await fetchOverview();
      }
      syncAutoRefresh();
    });

    document.getElementById("btn-toggle-invite-mode")?.addEventListener("click", () => {
      adminState.error = "";
      if (adminState.inviteMode || adminState.inviteFromUrl) {
        adminState.inviteMode = false;
        adminState.inviteFromUrl = false;
        adminState.inviteCode = "";
      } else {
        adminState.inviteMode = true;
      }
      repaint();
    });

    document.getElementById("admin-invite-login-code")?.addEventListener("input", (e) => {
      adminState.inviteCode = String(e.target.value || "").trim().toUpperCase();
    });
    document.getElementById("admin-invite-login-email")?.addEventListener("input", (e) => {
      adminState.inviteEmail = String(e.target.value || "");
    });

    document.getElementById("admin-invite-login-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inviteCode = String(document.getElementById("admin-invite-login-code")?.value || adminState.inviteCode || "").trim().toUpperCase();
      const email = String(document.getElementById("admin-invite-login-email")?.value || adminState.inviteEmail || "").trim().toLowerCase();
      if (!inviteCode || !email) return;
      adminState.inviteCode = inviteCode;
      adminState.inviteEmail = email;
      adminState.loading = true;
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/login", {
        method: "POST",
        body: JSON.stringify({ inviteCode, email }),
      });
      adminState.loading = false;
      if (!res.ok) {
        adminState.error = res.data?.error || "Could not accept admin invite.";
        repaint();
        return;
      }
      adminState.token = res.data?.token || "";
      adminState.inviteCode = "";
      adminState.inviteFromUrl = false;
      adminState.inviteMode = false;
      adminState.inviteEmail = "";
      adminState.config = { ...(adminState.config || {}), authenticated: true, user: res.data.user };
      window.ChaiAdminOnAuthChange?.(true);
      if (res.data?.overview) {
        adminState.data = res.data.overview;
        syncLastCreatedInvite(adminState.data);
        repaint();
      } else {
        await fetchOverview();
      }
      syncAutoRefresh();
    });

    document.querySelectorAll("[data-approver-seen]").forEach((btn) =>
      btn.addEventListener("click", () => {
        try {
          window.localStorage?.setItem(btn.dataset.approverSeen, "1");
        } catch {}
        repaint();
      })
    );

    document.getElementById("btn-toggle-admin-access")?.addEventListener("click", () => {
      adminState.adminAccessExpanded = !adminState.adminAccessExpanded;
      repaint();
    });

    const hostSilent = document.getElementById("admin-host-silent");
    hostSilent?.addEventListener("input", () => {
      adminState.hostSilentInput = hostSilent.value;
    });
    document.getElementById("admin-host-silent-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const typed = String(hostSilent.value).trim();
      adminState.busyKey = "host-silent";
      repaint();
      const res = await apiJson("/api/analytics/host-silent", {
        method: "POST",
        body: JSON.stringify({ seconds: typed ? Number(typed) : null }),
      }).catch(() => ({ ok: false }));
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        adminState.hostSilentInput = null;
        showAdminToast(`A silent host is now replaced after ${res.data.hostSilent.seconds} seconds.`);
      } else {
        showAdminToast(res.data?.error || "Could not save. Please try again.", true);
      }
      repaint();
    });

    const stagingReport = document.getElementById("admin-staging-report");
    stagingReport?.addEventListener("input", () => {
      adminState.stagingReportInput = stagingReport.value;
    });
    document.getElementById("admin-staging-report-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const url = String(stagingReport.value).trim();
      adminState.busyKey = "staging-report";
      repaint();
      const res = await apiJson("/api/analytics/staging-report", {
        method: "POST",
        body: JSON.stringify({ url }),
      }).catch(() => ({ ok: false }));
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        adminState.stagingReportInput = null;
        adminState.openVersionIds.report = false;
        showAdminToast(url ? "The link to the screens is saved." : "The link to the screens is removed.");
      } else {
        showAdminToast(res.data?.error || "Could not save. Please try again.", true);
      }
      repaint();
    });

    document.querySelectorAll("[data-admin-invite-email]").forEach((el) =>
      el.addEventListener("input", () => {
        if (el.id === "admin-invite-github") adminState.inviteGithubInput = el.value;
        else adminState.inviteEmailInput = el.value;
      })
    );

    document.getElementById("admin-invite-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = String(document.getElementById("admin-invite-email")?.value || adminState.inviteEmailInput || "").trim().toLowerCase();
      if (!email) return;
      adminState.inviteEmailInput = email;
      adminState.busyKey = "admin-invite-create";
      adminState.error = "";
      repaint();
      const res = await apiJson("/api/analytics/admin-invites", {
        method: "POST",
        body: JSON.stringify(
          adminState.inviteGithubInput.trim() ? { email, githubLogin: adminState.inviteGithubInput.trim() } : { email }
        ),
      });
      adminState.busyKey = "";
      if (!res.ok) {
        adminState.error = res.data?.error || "Could not create admin invite.";
        showAdminToast(adminState.error, true);
        repaint();
        return;
      }
      adminState.inviteEmailInput = "";
      adminState.inviteGithubInput = "";
      adminState.lastCreatedInvite = res.data?.invite || null;
      if (res.data?.overview) {
        adminState.data = res.data.overview;
      }
      showAdminToast(res.data?.invite ? `Admin invite created for ${email}.` : `${email} is now named to approve releases.`);
      repaint();
    });

    document.querySelectorAll("[data-copy-invite]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const path = btn.dataset.copyPath || (btn.dataset.copyInvite ? `/admin?invite=${btn.dataset.copyInvite}` : "");
        copyInviteLink(path);
      })
    );

    document.querySelectorAll("[data-revoke-invite]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const code = String(btn.dataset.revokeInvite || "").trim().toUpperCase();
        if (!code) return;
        const email = String(btn.dataset.revokeEmail || "").trim().toLowerCase();
        const label = email || code;
        if (typeof window.confirm === "function" && !window.confirm(`Revoke the pending admin invite for ${label}?`)) {
          return;
        }
        adminState.busyKey = `admin-revoke-${code}`;
        adminState.error = "";
        repaint();
        const res = await apiJson("/api/analytics/admin-invites/revoke", {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        adminState.busyKey = "";
        if (!res.ok) {
          adminState.error = res.data?.error || "Could not revoke invite.";
          showAdminToast(adminState.error, true);
        } else {
          if (res.data?.overview) adminState.data = res.data.overview;
          syncLastCreatedInvite(adminState.data);
          showAdminToast("Invite revoked.");
        }
        repaint();
      })
    );

    document.querySelectorAll("[data-remove-admin]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const email = String(btn.dataset.removeAdmin || "").trim().toLowerCase();
        if (!email) return;
        if (
          typeof window.confirm === "function" &&
          !window.confirm(
            `Remove admin access for ${email}? They will be signed out and any pending admin invites they created will be revoked.`
          )
        ) {
          return;
        }
        adminState.busyKey = `admin-remove-${email}`;
        adminState.error = "";
        repaint();
        const res = await apiJson("/api/analytics/admins/remove", {
          method: "POST",
          body: JSON.stringify({ email }),
        });
        adminState.busyKey = "";
        if (!res.ok) {
          adminState.error = res.data?.error || "Could not remove admin.";
          showAdminToast(adminState.error, true);
        } else {
          if (res.data?.overview) adminState.data = res.data.overview;
          showAdminToast(`Removed admin access for ${email}.`);
        }
        repaint();
      })
    );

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
          ? `Issue #${issueNum} marked ${priorityVal}. A team can claim it now.`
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

    document.querySelectorAll("[data-version-ids]").forEach((el) =>
      el.addEventListener("toggle", () => {
        adminState.openVersionIds[el.dataset.versionIds] = el.open;
      })
    );

    document.getElementById("btn-toggle-rejected")?.addEventListener("click", () => {
      adminState.rejectedExpanded = !adminState.rejectedExpanded;
      repaint();
    });
    document.getElementById("btn-toggle-done")?.addEventListener("click", () => {
      adminState.doneExpanded = !adminState.doneExpanded;
      repaint();
    });

    const handleIssueAction = async (issueNum, url, payload, okMsg, failMsg) => {
      adminState.busyKey = `issue-${issueNum}`;
      adminState.error = "";
      repaint();
      const res = await apiJson(url, { method: "POST", body: JSON.stringify(payload) });
      adminState.busyKey = "";
      if (res.ok) {
        adminState.data = res.data;
        adminState.rejectingNum = 0;
        adminState.rejectReason = "";
        showAdminToast(okMsg);
      } else {
        adminState.error = res.data?.error || failMsg;
        showAdminToast(adminState.error, true);
      }
      repaint();
    };

    document.querySelectorAll("[data-open-reject]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.rejectingNum = Number(el.dataset.openReject);
        adminState.rejectReason = "";
        repaint();
        document.querySelector("[data-reject-reason]")?.focus();
      })
    );
    document.querySelectorAll("[data-cancel-reject]").forEach((el) =>
      el.addEventListener("click", () => {
        adminState.rejectingNum = 0;
        adminState.rejectReason = "";
        repaint();
      })
    );
    document.querySelectorAll("[data-reject-reason]").forEach((el) =>
      el.addEventListener("input", () => {
        adminState.rejectReason = el.value;
      })
    );
    document.querySelectorAll("[data-reject-form]").forEach((form) =>
      form.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const num = Number(form.dataset.rejectForm);
        const reason = String(adminState.rejectReason || "").trim();
        if (!reason) {
          showAdminToast("Please give a reason. It will be visible on GitHub.", true);
          return;
        }
        handleIssueAction(
          num,
          "/api/analytics/issue-reject",
          { issueNumber: num, reason },
          `Issue #${num} rejected and closed as not planned.`,
          `Could not reject issue #${num}.`
        );
      })
    );
    document.querySelectorAll("[data-reopen-issue]").forEach((el) =>
      el.addEventListener("click", () => {
        const num = Number(el.dataset.reopenIssue);
        handleIssueAction(
          num,
          "/api/analytics/issue-reopen",
          { issueNumber: num },
          `Issue #${num} reopened. It is back in New Issues.`,
          `Could not reopen issue #${num}.`
        );
      })
    );

    document.querySelectorAll("[data-set-issue-priority]").forEach((el) =>
      el.addEventListener("click", () =>
        handleSetIssuePriority(el.dataset.setIssuePriority, el.dataset.priorityVal || "")
      )
    );

    document.getElementById("btn-admin-logout")?.addEventListener("click", async () => {
      adminState.signingOut = true;
      adminState.error = "";
      stopAutoRefresh();
      repaint();
      const res = await apiJson("/api/analytics/logout", { method: "POST", body: JSON.stringify({}) }).catch(() => null);
      if (!res?.ok || res.data?.ok !== true) {
        adminState.signingOut = false;
        adminState.error = "Could not sign out. Please try again.";
        syncAutoRefresh();
        repaint();
        document.getElementById("btn-admin-logout")?.focus();
        return;
      }
      try {
        window.google?.accounts?.id?.disableAutoSelect();
      } catch {}
      // The server cleared the session cookie. Reload to drop credentials and dashboard data from memory.
      window.location.reload();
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

    document.getElementById("admin-places-period")?.addEventListener("change", (event) => {
      adminState.placesPeriod = event.target.value;
      repaint();
    });

    document.querySelectorAll("[data-growth-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.growthRange = Number(btn.dataset.growthRange) === 7 ? 7 : 30;
        repaint();
      });
    });

    document.querySelectorAll("[data-room-window]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.roomWindow = btn.dataset.roomWindow;
        repaint();
      });
    });

    document.querySelectorAll("[data-game-funnel-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.gameFunnelRange = Number(btn.dataset.gameFunnelRange) === 7 ? 7 : 30;
        repaint();
      });
    });

    const toggleGameFunnelSort = (col) => {
      if (adminState.gameFunnelSortBy === col) {
        adminState.gameFunnelSortDir = adminState.gameFunnelSortDir === "asc" ? "desc" : "asc";
      } else {
        adminState.gameFunnelSortBy = col;
        adminState.gameFunnelSortDir = col === "game" ? "asc" : "desc";
      }
      repaint();
    };

    document.querySelectorAll("[data-gf-sort]").forEach((th) => {
      const col = th.dataset.gfSort;
      th.addEventListener("click", () => toggleGameFunnelSort(col));
      th.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggleGameFunnelSort(col);
        }
      });
    });

    document.querySelectorAll("[data-party-daily]").forEach((el) => {
      el.addEventListener("toggle", () => {
        adminState.partyDailyOpen = el.open;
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

    document.querySelectorAll("[data-insights-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        adminState.insightsRange = Number(btn.dataset.insightsRange) === 7 ? 7 : 30;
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
      syncInviteFromUrl();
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
