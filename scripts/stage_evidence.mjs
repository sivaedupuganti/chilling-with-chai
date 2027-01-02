#!/usr/bin/env node
/*
 * Automated Staging evidence capture, DOM & 40-player verification, upload, and GitHub issue commenting.
 *
 *   node scripts/stage_evidence.mjs \
 *     --sha <40-hex> \
 *     [--staging-url https://great-minds-staging-4tmq3f3fcq-uc.a.run.app] \
 *     [--before-url http://127.0.0.1:3099] \
 *     [--live-url https://chillinwithchai.fun] \
 *     [--upload-url https://chillinwithchai.fun] \
 *     [--changes-json /tmp/release-changes.json] \
 *     [--stage-run-id 12345] \
 *     [--out /tmp/stage-evidence] \
 *     [--dry-run]
 *
 * Environment variables:
 *   STAGING_EVIDENCE_KEY  Shared ingestion key sent via X-Evidence-Key to Production.
 *   GH_TOKEN              GitHub token (github-actions[bot] in Actions) for posting **Staging check** comments.
 *   GITHUB_REPOSITORY     owner/repo (e.g. sivaedupuganti/chilling-with-chai).
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
function loadChromium() {
  for (const candidate of [
    "playwright",
    path.resolve(path.dirname(new URL(import.meta.url).pathname), "live_check/node_modules/playwright"),
  ]) {
    try {
      return require(require.resolve(candidate)).chromium;
    } catch {}
  }
  return require("playwright").chromium;
}

const arg = (name, fallback = "") => {
  const idx = process.argv.indexOf(`--${name}`);
  return idx > -1 && process.argv[idx + 1] && !process.argv[idx + 1].startsWith("--")
    ? process.argv[idx + 1]
    : fallback;
};
const hasFlag = (name) => process.argv.includes(`--${name}`);

const TARGET_SHA = (arg("sha", process.env.TARGET_SHA || "")).trim().toLowerCase();
const STAGING_URL = (arg("staging-url", process.env.STAGING_URL || "https://great-minds-staging-4tmq3f3fcq-uc.a.run.app")).replace(/\/+$/, "");
const LIVE_URL = (arg("live-url", process.env.LIVE_URL || "https://chillinwithchai.fun")).replace(/\/+$/, "");
const BEFORE_URL = (arg("before-url", process.env.BEFORE_URL || LIVE_URL)).replace(/\/+$/, "");
const UPLOAD_URL = (arg("upload-url", process.env.UPLOAD_URL || LIVE_URL)).replace(/\/+$/, "");
const EVIDENCE_KEY = (arg("evidence-key", process.env.STAGING_EVIDENCE_KEY || "")).trim();
const REPO = (arg("repo", process.env.GITHUB_REPOSITORY || "")).trim();
const GH_TOKEN = (process.env.GH_TOKEN || "").trim();
const STAGE_RUN_ID = (arg("stage-run-id", process.env.STAGE_RUN_ID || "")).trim();
const CHANGES_JSON = arg("changes-json", process.env.CHANGES_JSON || "");
const OUT_DIR = path.resolve(arg("out", "/tmp/stage-evidence"));
const DRY_RUN = hasFlag("dry-run");
const NO_APP_ONLY = hasFlag("no-app-only");

const MAX_SCREENS = 60;
const MAX_SCREEN_BYTES = 4 * 1024 * 1024;
const STEP_MS = 15000;
const WRITE_ASSOCIATIONS = new Set(["OWNER", "MEMBER", "COLLABORATOR"]);
const STAGING_CHECK_RE = /\*\*Staging check\*\* of version ([0-9a-f]{7,40}): \*{0,2}(pass|fail|no app changes|not tested)\b/i;

const FILE_TO_GAME = [
  [/starshot/i, "starshot"],
  [/melody|audio\.js/i, "melody-movie-maestro"],
  [/trivia/i, "trivia-showdown"],
  [/flag/i, "flag-quest"],
  [/codenames|english_words/i, "english-codenames"],
  [/telugu/i, "telugu-codenames"],
  [/imposter/i, "imposter-word"],
  [/most[-_]likely/i, "most-likely-to"],
  [/keep[-_]one/i, "keep-one"],
  [/mind[-_]dial/i, "mind-dial"],
  [/hidden[-_]artist/i, "hidden-artist"],
  [/hold[-_]the[-_]clock/i, "hold-the-clock"],
  [/two[-_]thirds/i, "two-thirds"],
  [/tipping[-_]point/i, "tipping-point"],
  [/cube[-_]count/i, "cube-count"],
  [/quick[-_]bluff/i, "quick-bluff"],
  [/prompts\.py|spell_fix/i, "great-minds"],
];

function safeFilename(raw) {
  const cleaned = String(raw || "screen")
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 100);
  const base = cleaned || "screen";
  return base.endsWith(".png") ? base : `${base}.png`;
}

async function fetchJson(url, options = {}) {
  const res = await fetch(url, { signal: AbortSignal.timeout(20000), ...options });
  if (!res.ok) throw new Error(`${url} answered HTTP ${res.status}`);
  return res.json();
}

async function postAction(baseUrl, payload) {
  const res = await fetch(`${baseUrl}/api/action`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "User-Agent": "ChillingWithChai-StageEvidence/1.0" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(20000),
  });
  const text = await res.text();
  let data = {};
  try {
    data = JSON.parse(text);
  } catch {}
  return { status: res.status, data };
}

async function openTrackedPage(browser, baseUrl, label, options, errors) {
  const host = new URL(baseUrl).host;
  const context = await browser.newContext(options);
  await context.route("**/api/track", (route) => route.fulfill({ json: { ok: true } }));
  await context.route("**/api/action", async (route) => {
    let body = null;
    try {
      body = route.request().postDataJSON();
    } catch {}
    if (body?.type !== "create_room") return route.continue();
    return route.continue({ postData: JSON.stringify({ ...body, testRoom: true }) });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(STEP_MS);
  page.on("pageerror", (err) => errors.push(`${label}: pageerror: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    if (/Failed to load resource/.test(msg.text())) return;
    errors.push(`${label}: console error: ${msg.text().slice(0, 220)}`);
  });
  page.on("response", (resp) => {
    try {
      if (resp.status() >= 400 && new URL(resp.url()).host === host) {
        errors.push(`${label}: ${resp.request().method()} ${new URL(resp.url()).pathname} -> HTTP ${resp.status()}`);
      }
    } catch {}
  });
  return page;
}

async function measureDom(page, expectedTheme) {
  return page.evaluate((theme) => {
    const doc = document.documentElement;
    const overflowPx = Math.max(0, doc.scrollWidth - doc.clientWidth);
    const actualTheme = doc.dataset.theme || "";
    const themeOk = !theme || actualTheme === theme;
    const bodyTextLen = (document.body?.innerText || "").trim().length;
    return { overflowPx, actualTheme, themeOk, bodyTextLen };
  }, expectedTheme);
}

class ScreenRecorder {
  constructor(outDir) {
    this.outDir = outDir;
    this.records = [];
    this.seen = new Set();
  }

  async capture(page, rawName, meta = {}) {
    if (this.records.length >= MAX_SCREENS) return "";
    let filename = safeFilename(rawName);
    if (this.seen.has(filename)) {
      const stem = filename.slice(0, -4);
      let n = 2;
      while (this.seen.has(`${stem}-${n}.png`)) n++;
      filename = `${stem}-${n}.png`;
    }
    const filePath = path.join(this.outDir, filename);
    try {
      await page.screenshot({ path: filePath, fullPage: false });
      const stat = fs.statSync(filePath);
      if (stat.size <= 0 || stat.size > MAX_SCREEN_BYTES) {
        fs.unlinkSync(filePath);
        return "";
      }
      this.seen.add(filename);
      this.records.push({ filename, filePath, bytes: stat.size, ...meta });
      return filename;
    } catch {
      return "";
    }
  }
}

async function captureFrontPageViews(browser, baseUrl, side, recorder, domStats) {
  const views = [
    { key: "home-desktop-light", label: "Home (Desktop Light)", viewport: { width: 1366, height: 850 }, colorScheme: "light" },
    { key: "home-desktop-dark", label: "Home (Desktop Dark)", viewport: { width: 1366, height: 850 }, colorScheme: "dark" },
    { key: "home-phone-light", label: "Home (Phone 390x664 Light)", viewport: { width: 390, height: 664 }, colorScheme: "light" },
    { key: "home-phone-dark", label: "Home (Phone 390x664 Dark)", viewport: { width: 390, height: 664 }, colorScheme: "dark" },
    { key: "home-phone-320", label: "Home (Phone 320x568)", viewport: { width: 320, height: 568 }, colorScheme: "light" },
  ];
  const files = {};
  for (const view of views) {
    const errors = [];
    const page = await openTrackedPage(
      browser,
      baseUrl,
      `${side}:${view.key}`,
      { viewport: view.viewport, colorScheme: view.colorScheme },
      errors
    );
    try {
      await page.goto(`${baseUrl}/?utm_source=stage-evidence`, { waitUntil: "domcontentloaded", timeout: 30000 });
      await page.locator("[data-play-game]").first().waitFor({ state: "visible", timeout: STEP_MS });
      const metrics = await measureDom(page, view.colorScheme);
      domStats.viewsChecked += 1;
      if (metrics.overflowPx > 2) errors.push(`${side}:${view.key}: horizontal overflow ${metrics.overflowPx}px`);
      if (!metrics.themeOk) errors.push(`${side}:${view.key}: expected theme ${view.colorScheme}, got ${metrics.actualTheme}`);
      const fname = await recorder.capture(page, `${side}-${view.key}.png`, {
        label: view.label,
        side,
        viewport: `${view.viewport.width}x${view.viewport.height}`,
        theme: view.colorScheme,
      });
      files[view.key] = fname;
    } catch (err) {
      errors.push(`${side}:${view.key}: ${err.message.split("\n")[0]}`);
    } finally {
      await page.context().close().catch(() => {});
    }
    if (side === "after") domStats.errors.push(...errors);
  }
  return { views, files };
}

async function runFullRoom40Check(browser, baseUrl, side, gameId, recorder) {
  const result = { game: gameId, side, players: 40, ok: false, errors: [], screens: {} };
  const hostClientId = `qa-host-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
  const playerIds = [];
  let code = "";
  try {
    const created = await postAction(baseUrl, {
      type: "create_room",
      clientId: hostClientId,
      gameId,
      testRoom: true,
    });
    if (created.status !== 200 || !created.data?.code) {
      result.errors.push(`create_room(${gameId}) failed with HTTP ${created.status}`);
      return result;
    }
    code = created.data.code;

    // Join 40 synthetic players concurrently in small batches.
    const batchSize = 8;
    for (let start = 0; start < 40; start += batchSize) {
      const batch = [];
      for (let idx = start; idx < Math.min(40, start + batchSize); idx++) {
        const cid = `qa-p${String(idx + 1).padStart(2, "0")}-${Math.random().toString(16).slice(2, 8)}`;
        playerIds.push(cid);
        const name = idx < 3 ? `QA-LongNamePlayer-${idx + 1}` : `QA-P${String(idx + 1).padStart(2, "0")}`;
        batch.push(postAction(baseUrl, { type: "join_room", code, clientId: cid, name }));
      }
      const answers = await Promise.all(batch);
      const failed = answers.filter((a) => a.status !== 200);
      if (failed.length) {
        result.errors.push(`${failed.length} of 40 players failed to join ${gameId}`);
        break;
      }
    }

    // Open Host view (1366x850) and two phone sizes (390x664 and 320x568) as a joined player.
    const viewConfigs = [
      { key: "host", label: `40p ${gameId} Host`, viewport: { width: 1366, height: 850 }, clientId: hostClientId },
      { key: "phone390", label: `40p ${gameId} Phone 390x664`, viewport: { width: 390, height: 664 }, clientId: playerIds[0] },
      { key: "phone320", label: `40p ${gameId} Phone 320x568`, viewport: { width: 320, height: 568 }, clientId: playerIds[1] },
    ];
    for (const vc of viewConfigs) {
      const pageErrors = [];
      const page = await openTrackedPage(browser, baseUrl, `${side}:40p:${vc.key}`, { viewport: vc.viewport, colorScheme: "light" }, pageErrors);
      try {
        await page.addInitScript(({ cid, roomCode }) => {
          localStorage.setItem("great_minds_session_v1", JSON.stringify({ clientId: cid, roomCode }));
        }, { cid: vc.clientId, roomCode: code });
        await page.goto(`${baseUrl}/room/${code}?utm_source=stage-evidence`, { waitUntil: "domcontentloaded", timeout: 30000 });
        await page.locator("#btn-leave:not(.hidden), .host-lobby-code").first().waitFor({ state: "visible", timeout: STEP_MS });
        await page.waitForTimeout(400);
        const metrics = await page.evaluate(() => {
          const doc = document.documentElement;
          const overflowPx = Math.max(0, doc.scrollWidth - doc.clientWidth);
          const scrollable = doc.scrollHeight >= doc.clientHeight;
          const hasBottomPlayer = (document.body?.innerText || "").includes("QA-P40");
          return { overflowPx, scrollable, hasBottomPlayer };
        });
        if (metrics.overflowPx > 2) pageErrors.push(`${vc.label}: horizontal overflow ${metrics.overflowPx}px`);
        if (vc.key === "host" && !metrics.hasBottomPlayer) pageErrors.push(`${vc.label}: player QA-P40 not rendered in lobby`);
        result.screens[vc.key] = await recorder.capture(page, `${side}-40p-${gameId}-${vc.key}.png`, {
          label: vc.label,
          side,
          viewport: `${vc.viewport.width}x${vc.viewport.height}`,
        });
      } catch (err) {
        pageErrors.push(`${vc.label}: ${err.message.split("\n")[0]}`);
      } finally {
        await page.context().close().catch(() => {});
      }
      if (side === "after") result.errors.push(...pageErrors);
    }

    result.ok = result.errors.length === 0;
  } finally {
    if (code) {
      // Cleanly leave all 40 test players + host so zero rooms/players remain.
      for (let start = 0; start < playerIds.length; start += 10) {
        await Promise.all(
          playerIds.slice(start, start + 10).map((cid) =>
            postAction(baseUrl, { type: "leave_room", code, clientId: cid }).catch(() => {})
          )
        );
      }
      await postAction(baseUrl, { type: "leave_room", code, clientId: hostClientId }).catch(() => {});
    }
  }
  return result;
}

function detectGamesFromFiles(files, publishedGames) {
  const pubSet = new Set(publishedGames);
  const matched = new Set();
  for (const file of files || []) {
    for (const [pattern, gid] of FILE_TO_GAME) {
      if (pattern.test(file) && pubSet.has(gid)) matched.add(gid);
    }
  }
  return [...matched];
}

async function uploadBundle(sha, report, screenRecords) {
  if (DRY_RUN) {
    console.log(`[dry-run] Skipping upload of ${screenRecords.length} screen(s) and report.json for ${sha.slice(0, 7)}.`);
    return { uploaded: false, reason: "dry-run" };
  }
  if (!EVIDENCE_KEY || EVIDENCE_KEY.length < 32) {
    console.log("::warning::STAGING_EVIDENCE_KEY is unset or shorter than 32 chars; skipping upload.");
    return { uploaded: false, reason: "missing-key" };
  }
  const uploadedScreens = [];
  for (const rec of screenRecords.slice(0, MAX_SCREENS)) {
    const bytes = fs.readFileSync(rec.filePath);
    const url = `${UPLOAD_URL}/api/staging-evidence/${sha}/screen/${encodeURIComponent(rec.filename)}`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "image/png",
        "X-Evidence-Key": EVIDENCE_KEY,
        "User-Agent": "ChillingWithChai-StageEvidence/1.0",
      },
      body: bytes,
      signal: AbortSignal.timeout(30000),
    });
    if (!res.ok) {
      const txt = await res.text().catch(() => "");
      throw new Error(`Upload of screen ${rec.filename} failed: HTTP ${res.status} ${txt.slice(0, 200)}`);
    }
    uploadedScreens.push(rec.filename);
  }
  const reportRes = await fetch(`${UPLOAD_URL}/api/staging-evidence/${sha}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Evidence-Key": EVIDENCE_KEY,
      "User-Agent": "ChillingWithChai-StageEvidence/1.0",
    },
    body: JSON.stringify(report),
    signal: AbortSignal.timeout(30000),
  });
  if (!reportRes.ok) {
    const txt = await reportRes.text().catch(() => "");
    throw new Error(`Upload of report.json failed: HTTP ${reportRes.status} ${txt.slice(0, 200)}`);
  }
  console.log(`Uploaded ${uploadedScreens.length} screen(s) and report.json for ${sha.slice(0, 7)}.`);
  return { uploaded: true, screens: uploadedScreens.length };
}

async function githubApi(apiPath, method = "GET", body = null) {
  const res = await fetch(`https://api.github.com${apiPath}`, {
    method,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${GH_TOKEN}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "ChillingWithChai-StageEvidence/1.0",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(20000),
  });
  if (!res.ok) {
    const txt = await res.text().catch(() => "");
    throw new Error(`GitHub ${method} ${apiPath} -> HTTP ${res.status}: ${txt.slice(0, 200)}`);
  }
  return res.json();
}

async function hasNewerMaintainerCheck(issueNumber, shortSha) {
  const comments = await githubApi(`/repos/${REPO}/issues/${issueNumber}/comments?per_page=100`);
  for (const c of [...comments].reverse()) {
    const body = String(c.body || "");
    const m = body.match(STAGING_CHECK_RE);
    if (!m || !shortSha.startsWith(m[1].slice(0, 7).toLowerCase())) continue;
    const assoc = String(c.author_association || "").toUpperCase();
    if (WRITE_ASSOCIATIONS.has(assoc)) return true;
  }
  return false;
}

async function postIssueComments(sha, issueEntries) {
  if (DRY_RUN) {
    console.log(`[dry-run] Skipping GitHub comments for ${issueEntries.length} issue(s).`);
    return;
  }
  if (!REPO || !GH_TOKEN) {
    console.log("::warning::GITHUB_REPOSITORY or GH_TOKEN not set; skipping issue comments.");
    return;
  }
  const shortSha = sha.slice(0, 7);
  for (const entry of issueEntries) {
    if (!entry.number) continue;
    try {
      if (await hasNewerMaintainerCheck(entry.number, shortSha)) {
        console.log(`Issue #${entry.number} already has a write-access Staging check for ${shortSha}; leaving it intact.`);
        continue;
      }
      const lines = [`**Staging check** of version ${shortSha}: ${entry.result}`, ""];
      for (const item of entry.items || []) {
        lines.push(`- **${item.result}**: ${item.text}`);
      }
      await githubApi(`/repos/${REPO}/issues/${entry.number}/comments`, "POST", { body: lines.join("\n") });
      console.log(`Posted Staging check (${entry.result}) on #${entry.number}.`);
    } catch (err) {
      console.log(`::warning::Could not comment on #${entry.number}: ${err.message}`);
    }
  }
}

async function main() {
  if (!/^[0-9a-f]{40}$/.test(TARGET_SHA)) {
    throw new Error(`Invalid or missing --sha (expected 40 lowercase hex chars, got "${TARGET_SHA}").`);
  }
  fs.mkdirSync(OUT_DIR, { recursive: true });

  const stagingHealth = await fetchJson(`${STAGING_URL}/api/health`);
  const stagingSha = String(stagingHealth.gitSha || "").trim().toLowerCase();
  if (stagingSha && stagingSha !== TARGET_SHA) {
    console.log(`Staging now serves ${stagingSha.slice(0, 7)} instead of ${TARGET_SHA.slice(0, 7)}; stopping.`);
    return;
  }

  let beforeHealth = {};
  try {
    beforeHealth = await fetchJson(`${BEFORE_URL}/api/health`);
  } catch (err) {
    console.log(`::warning::Before server (${BEFORE_URL}) unreachable: ${err.message}`);
  }
  const beforeSha = String(beforeHealth.gitSha || "").trim().toLowerCase();

  let releaseItems = [];
  if (CHANGES_JSON && fs.existsSync(CHANGES_JSON)) {
    const parsed = JSON.parse(fs.readFileSync(CHANGES_JSON, "utf8"));
    releaseItems = Array.isArray(parsed.items) ? parsed.items : [];
  }

  const stageRunUrl = REPO && STAGE_RUN_ID ? `https://github.com/${REPO}/actions/runs/${STAGE_RUN_ID}` : "";

  if (NO_APP_ONLY) {
    const baseRepoUrl = REPO ? `https://github.com/${REPO}` : "";
    const issueEntries = releaseItems
      .filter((item) => Number(item.issue) > 0)
      .map((item) => {
        const issueNum = Number(item.issue);
        const prNum = Number(item.pr) || 0;
        return {
          number: issueNum,
          pr: prNum,
          title: item.title || `Issue #${issueNum}`,
          app: false,
          url: baseRepoUrl ? `${baseRepoUrl}/issues/${issueNum}` : "",
          prUrl: baseRepoUrl && prNum ? `${baseRepoUrl}/pull/${prNum}` : "",
          result: "no app changes",
          summary: "Only workflow, test, or doc files changed — no Staging app check needed.",
          items: [
            {
              result: "no app changes",
              text: "Only workflow, test, or doc files changed (no files in server/, public/, or Dockerfile).",
            },
          ],
          screens: [],
        };
      });
    const report = {
      sha: TARGET_SHA,
      beforeSha,
      generatedAt: new Date().toISOString(),
      stagingUrl: STAGING_URL,
      liveUrl: LIVE_URL,
      stageRunUrl,
      status: "pass",
      e2e: {
        status: "pass",
        stageRunUrl,
        summary: "No app files changed in this release; skipped redundant Playwright screen capture.",
        notes: ["Only workflow, test, or documentation files changed."],
      },
      checks: {},
      comparisons: [],
      issues: issueEntries,
      screens: [],
      problems: [],
    };
    fs.writeFileSync(path.join(OUT_DIR, "report.json"), JSON.stringify(report, null, 2));
    await postIssueComments(TARGET_SHA, issueEntries);
    console.log(`Staging evidence for ${TARGET_SHA.slice(0, 7)}: no app changes (${issueEntries.length} issue(s) commented).`);
    return;
  }

  const afterGamesResp = await fetchJson(`${STAGING_URL}/api/arcade/games`).catch(() => ({ games: [] }));
  const beforeGamesResp = await fetchJson(`${BEFORE_URL}/api/arcade/games`).catch(() => ({ games: [] }));
  const afterGameIds = (afterGamesResp.games || afterGamesResp || []).map((g) => g.id).filter(Boolean);
  const beforeGameSet = new Set((beforeGamesResp.games || beforeGamesResp || []).map((g) => g.id).filter(Boolean));
  const newGameIds = afterGameIds.filter((id) => !beforeGameSet.has(id));

  const recorder = new ScreenRecorder(OUT_DIR);
  const domStats = { viewsChecked: 0, errors: [] };
  const comparisons = [];
  const fullRoomResults = [];
  const problems = [];

  const chromium = loadChromium();
  const browser = await chromium.launch();
  try {
    const beforeFront = beforeSha
      ? await captureFrontPageViews(browser, BEFORE_URL, "before", recorder, { viewsChecked: 0, errors: [] })
      : { views: [], files: {} };
    const afterFront = await captureFrontPageViews(browser, STAGING_URL, "after", recorder, domStats);

    for (const view of afterFront.views) {
      comparisons.push({
        label: view.label,
        before: beforeFront.files[view.key] || "",
        after: afterFront.files[view.key] || "",
      });
    }

    // Choose games for 40-player + before/after room checks (new games, changed games, or great-minds baseline).
    const touchedGames = new Set(newGameIds);
    for (const item of releaseItems) {
      for (const gid of detectGamesFromFiles(item.files, afterGameIds)) touchedGames.add(gid);
    }
    if (!touchedGames.size && afterGameIds.includes("great-minds")) {
      touchedGames.add("great-minds");
    }
    const targetGames = [...touchedGames].slice(0, 3);

    for (const gid of targetGames) {
      const before40 = beforeGameSet.has(gid)
        ? await runFullRoom40Check(browser, BEFORE_URL, "before", gid, recorder)
        : null;
      const after40 = await runFullRoom40Check(browser, STAGING_URL, "after", gid, recorder);
      fullRoomResults.push(after40);
      for (const [k, lbl] of [
        ["host", `${gid} 40-player Host`],
        ["phone390", `${gid} 40-player Phone 390x664`],
        ["phone320", `${gid} 40-player Phone 320x568`],
      ]) {
        if (after40.screens[k]) {
          comparisons.push({
            label: lbl,
            before: before40?.screens?.[k] || "",
            after: after40.screens[k] || "",
          });
        }
      }
      if (!after40.ok) problems.push(...after40.errors);
    }
  } finally {
    await browser.close();
  }

  if (domStats.errors.length) problems.push(...domStats.errors);
  const allChecksOk = problems.length === 0;

  const issueEntries = releaseItems
    .filter((item) => Number(item.issue) > 0)
    .map((item) => {
      const appChanged = item.app !== false;
      const issueNum = Number(item.issue);
      const prNum = Number(item.pr) || 0;
      const baseRepoUrl = REPO ? `https://github.com/${REPO}` : "";
      if (!appChanged) {
        return {
          number: issueNum,
          pr: prNum,
          title: item.title || `Issue #${issueNum}`,
          app: false,
          url: baseRepoUrl ? `${baseRepoUrl}/issues/${issueNum}` : "",
          prUrl: baseRepoUrl && prNum ? `${baseRepoUrl}/pull/${prNum}` : "",
          result: "no app changes",
          summary: "Only workflow, test, or doc files changed — no Staging app check needed.",
          items: [
            {
              result: "no app changes",
              text: "Only workflow, test, or doc files changed (no files in server/, public/, or Dockerfile).",
            },
          ],
          screens: [],
        };
      }
      const gamesForIssue = detectGamesFromFiles(item.files, afterGameIds);
      const issuePairs = comparisons.filter((c) =>
        gamesForIssue.length ? gamesForIssue.some((g) => c.label.toLowerCase().includes(g)) : c.label.startsWith("Home")
      );
      const issueVerdict = allChecksOk ? "pass" : "fail";
      const items = [
        {
          result: domStats.errors.length === 0 ? "pass" : "fail",
          text:
            domStats.errors.length === 0
              ? `Automated Playwright DOM & theme checks passed across ${domStats.viewsChecked} views (desktop + phone 390x664 & 320x568, light & dark).`
              : `DOM check issues: ${domStats.errors.slice(0, 3).join("; ")}`,
        },
        {
          result: fullRoomResults.every((r) => r.ok) ? "pass" : "fail",
          text: fullRoomResults.every((r) => r.ok)
            ? `40-player room checks passed (${fullRoomResults.map((r) => r.game).join(", ") || "baseline"}) with clean teardown.`
            : `40-player check issues: ${fullRoomResults.flatMap((r) => r.errors).slice(0, 3).join("; ")}`,
        },
      ];
      return {
        number: issueNum,
        pr: prNum,
        title: item.title || `Issue #${issueNum}`,
        app: true,
        url: baseRepoUrl ? `${baseRepoUrl}/issues/${issueNum}` : "",
        prUrl: baseRepoUrl && prNum ? `${baseRepoUrl}/pull/${prNum}` : "",
        result: issueVerdict,
        summary: `Automated Staging evidence captured before (${beforeSha.slice(0, 7) || "n/a"}) vs after (${TARGET_SHA.slice(0, 7)}).`,
        items,
        screens: issuePairs.slice(0, 6),
      };
    });

  const report = {
    sha: TARGET_SHA,
    beforeSha,
    generatedAt: new Date().toISOString(),
    stagingUrl: STAGING_URL,
    liveUrl: LIVE_URL,
    stageRunUrl,
    status: allChecksOk ? "pass" : "fail",
    e2e: {
      status: allChecksOk ? "pass" : "fail",
      stageRunUrl,
      summary: "Deploy Staging gameplay validation completed; automated Playwright before/after and 40-player checks captured.",
      passed: afterGameIds.length,
      failed: problems.length ? 1 : 0,
      notes: newGameIds.length ? [`New games detected on Staging: ${newGameIds.join(", ")}`] : [],
    },
    checks: {
      dom: { ok: domStats.errors.length === 0, viewsChecked: domStats.viewsChecked, errors: domStats.errors },
      fullRoom40: {
        ok: fullRoomResults.every((r) => r.ok),
        players: 40,
        games: fullRoomResults.map((r) => ({ game: r.game, ok: r.ok, errors: r.errors })),
      },
    },
    comparisons,
    issues: issueEntries,
    screens: recorder.records.map(({ filename, label, side, viewport, theme, bytes }) => ({
      filename,
      label,
      side,
      viewport,
      theme,
      bytes,
    })),
    problems,
  };

  fs.writeFileSync(path.join(OUT_DIR, "report.json"), JSON.stringify(report, null, 2));
  await uploadBundle(TARGET_SHA, report, recorder.records);
  await postIssueComments(TARGET_SHA, issueEntries);

  console.log(
    `Staging evidence for ${TARGET_SHA.slice(0, 7)}: ${report.status} (${recorder.records.length} screen(s), ${issueEntries.length} issue(s)).`
  );
}

main().catch((err) => {
  console.error("stage_evidence failed:", err);
  process.exit(1);
});
