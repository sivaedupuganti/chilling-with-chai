// First-touch attribution and visit tracking.

const ATTRIBUTION_STORAGE_KEY = "chai_attribution_v1";
const VISIT_TRACKED_KEY = "chai_visit_tracked_v1";
const SESSION_STORAGE_KEY = "great_minds_session_v1"; // the same entry as in core.js

// The random id of this browser, so that somebody who comes back is counted once.
function getVisitorId() {
  try {
    const saved = JSON.parse(localStorage.getItem(SESSION_STORAGE_KEY) || "{}") || {};
    if (!saved.clientId) {
      saved.clientId = crypto.randomUUID ? crypto.randomUUID() : `id-${Math.random().toString(36).slice(2)}-${Date.now().toString(36)}`;
      localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(saved));
    }
    return saved.clientId;
  } catch {
    return "";
  }
}

function captureFirstTouchAttribution() {
  try {
    const existing = sessionStorage.getItem(ATTRIBUTION_STORAGE_KEY);
    if (existing) {
      const parsed = JSON.parse(existing);
      if (parsed && typeof parsed === "object") return parsed;
    }
  } catch {}
  const params = new URLSearchParams(window.location.search || "");
  const cleanParam = (k) => String(params.get(k) || "").trim().toLowerCase().slice(0, 64);
  let referrerHost = "";
  try {
    if (document.referrer) {
      const refHost = new URL(document.referrer).hostname.toLowerCase().replace(/^www\./, "");
      const selfHost = String(window.location.hostname || "").toLowerCase().replace(/^www\./, "");
      if (refHost && refHost !== selfHost) {
        referrerHost = refHost.slice(0, 80);
      }
    }
  } catch {}
  const attr = {
    utmSource: cleanParam("utm_source"),
    utmMedium: cleanParam("utm_medium"),
    utmCampaign: cleanParam("utm_campaign"),
    referrerHost,
  };
  try {
    sessionStorage.setItem(ATTRIBUTION_STORAGE_KEY, JSON.stringify(attr));
  } catch {}
  return attr;
}

function getAttribution() {
  return captureFirstTouchAttribution();
}

function trackGrowthEvent(event, extra = {}) {
  if (!event) return;
  try {
    fetch("/api/track", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        event,
        attribution: getAttribution(),
        ...extra,
      }),
      keepalive: true,
    }).catch(() => {});
  } catch {}
}

function trackSessionVisit(gameId = "") {
  captureFirstTouchAttribution();
  try {
    if (sessionStorage.getItem(VISIT_TRACKED_KEY)) return;
    sessionStorage.setItem(VISIT_TRACKED_KEY, "1");
    trackGrowthEvent("visit", { gameId, visitorId: getVisitorId() });
  } catch {}
}

window.ChaiTrackEvent = trackGrowthEvent;
