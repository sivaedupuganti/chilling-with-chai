#!/usr/bin/env node
/*
 * Evening & post-publish check of the live site, with real browser screens.
 *
 *   node scripts/live_check/check.js [--url https://chillinwithchai.fun] [--out /tmp/live-check] [--games id,id] [--repo <checkout>]
 *
 * Opens the site on a computer and on phones, then plays one round of every published game
 * through the buttons a player uses. It only ever enters rooms it created itself, and every
 * test player leaves at the end. Writes report.json and screenshots to --out.
 * Exit code: 0 all good, 1 a problem was found, 2 the check itself could not run.
 */
const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > -1 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
};
const BASE = arg("url", "https://chillinwithchai.fun").replace(/\/+$/, "");
const OUT = path.resolve(arg("out", "/tmp/live-check"));
const ONLY = arg("games", "").split(",").filter(Boolean);
const HOST = new URL(BASE).host;
// The label under which the test rooms show up in the owner's traffic sources.
const LABEL = "utm_source=evening-check";
const STEP_MS = 15000;

const PHONES = {
  "quick-bluff": 3,
  "most-likely-to": 3,
  "mind-dial": 3,
  "hidden-artist": 3,
  "english-codenames": 4,
  "telugu-codenames": 4,
  "imposter-word": 3,
  "keep-one": 3,
  "hold-the-clock": 3,
  "two-thirds": 3,
  "tipping-point": 3,
};
const NAMES = ["QA-Asha", "QA-Ben", "QA-Chitra", "QA-Dev"];

const report = { url: BASE, startedAt: new Date().toISOString(), problems: [], notes: [], pages: [], games: [] };
const secs = (since) => Math.round((Date.now() - since) / 100) / 10;

async function health() {
  const started = Date.now();
  const res = await fetch(`${BASE}/api/health`, { signal: AbortSignal.timeout(20000) });
  if (!res.ok) throw new Error(`/api/health answered ${res.status}`);
  return { ...(await res.json()), answeredInMs: Date.now() - started };
}

/** Opens one device with its own storage, and collects everything that goes wrong on it. */
async function openDevice(browser, label, options, bag) {
  const context = await browser.newContext(options);
  // Keep test visits out of the owner's visitor count.
  await context.route("**/api/track", (route) => route.fulfill({ json: { ok: true } }));
  // Mark the rooms as test rooms, so the site leaves them out of play counts, ranking and growth numbers.
  await context.route("**/api/action", async (route) => {
    let body = null;
    try { body = route.request().postDataJSON(); } catch {}
    if (body?.type !== "create_room") return route.continue();
    return route.continue({ postData: JSON.stringify({ ...body, testRoom: true }) });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(STEP_MS);
  page.label = label;
  page.on("pageerror", (e) => bag.errors.add(`${label}: script error: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    const from = m.location().url || "";
    // Failed downloads are reported below, with their address.
    if (/Failed to load resource/.test(m.text())) return;
    bag.errors.add(`${label}: console error: ${m.text().slice(0, 300)}${from ? ` (${from})` : ""}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400 && new URL(r.url()).host === HOST) bag.errors.add(`${label}: ${r.request().method()} ${r.url()} answered ${r.status()}`);
    else if (r.status() >= 400) bag.outside.add(`${new URL(r.url()).host} answered ${r.status()}`);
  });
  page.on("requestfailed", (r) => {
    const why = r.failure()?.errorText || "failed";
    const url = new URL(r.url());
    // Closing a page or leaving a room ends its live connection. That is normal.
    if (why === "net::ERR_ABORTED") return;
    if (url.host === HOST) bag.errors.add(`${label}: ${r.method()} ${url.pathname} failed: ${why}`);
    else bag.outside.add(`${url.host}: ${why}`);
  });
  return page;
}

/** What went wrong and which button or text was being waited for, on one line. */
const why = (e) => {
  const waiting = e.message.replace(/\x1b\[\d+m/g, "").match(/waiting for (.*)/);
  return e.message.split("\n")[0] + (waiting ? ` (waiting for ${waiting[1].slice(0, 160)})` : "");
};
const newBag = () => ({ errors: new Set(), outside: new Set() });
const shot = async (page, name) => {
  const file = path.join(OUT, `${name}.png`);
  await page.screenshot({ path: file }).catch(() => {});
  return file;
};
const has = (page, selector, options = {}) => page.locator(selector).first().waitFor({ state: "visible", ...options });

async function checkWidth(page, where, errors) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (extra > 2) errors.add(`${page.label}: ${where} is ${extra}px wider than the screen`);
}

// ---------------------------------------------------------------- pages

async function checkPages(browser) {
  let games = [];
  const views = [
    ["computer-light", { viewport: { width: 1366, height: 850 }, colorScheme: "light" }],
    ["computer-dark", { viewport: { width: 1366, height: 850 }, colorScheme: "dark" }],
    ["phone-light", { ...devices["iPhone 13"], defaultBrowserType: undefined, colorScheme: "light" }],
    ["phone-dark", { ...devices["iPhone 13"], defaultBrowserType: undefined, colorScheme: "dark" }],
  ];
  for (const [label, options] of views) {
    const bag = newBag();
    const entry = { page: `front page, ${label}`, ok: false };
    const page = await openDevice(browser, label, options, bag);
    const started = Date.now();
    try {
      await page.goto(`${BASE}/?${LABEL}`, { waitUntil: "domcontentloaded", timeout: 30000 });
      await has(page, "[data-play-game]");
      entry.seconds = secs(started);
      if (entry.seconds > 8) bag.errors.add(`${label}: front page took ${entry.seconds}s to show the games`);
      const shown = await page.$$eval("[data-play-game]", (els) => [...new Set(els.map((e) => e.dataset.playGame))]);
      if (!games.length) games = shown;
      const theme = await page.evaluate(() => document.documentElement.dataset.theme);
      if (theme !== options.colorScheme) bag.errors.add(`${label}: page theme is ${theme}`);
      await checkWidth(page, "front page", bag.errors);
      entry.screenshot = await shot(page, `front-${label}`);

      if (label === "computer-light") {
        await page.click("#btn-theme");
        if ((await page.evaluate(() => document.documentElement.dataset.theme)) !== "dark") bag.errors.add("the theme button did not switch to dark mode");
        await page.click("#btn-rules");
        await has(page, "#rules-modal:not(.hidden) .modal-card");
        await page.click("#rules-modal button[data-close-modal]");
      }
      if (label === "phone-light") {
        await page.click("#btn-nav-feedback");
        await page.waitForFunction(() => location.pathname === "/feedback");
        await page.locator("#view-root textarea, #view-root input").first().waitFor();
        await page.locator(".fb-issue-card").first().waitFor({ timeout: 5000 }).catch(() => {}); // the list may be empty
        await shot(page, "feedback-phone");
        // This page hides what is too wide instead of scrolling, so measure its cards.
        const cut = await page.evaluate(() => Math.max(0, ...[...document.querySelectorAll(".fb-hub-card")].map((e) => Math.round(e.getBoundingClientRect().right - innerWidth))));
        if (cut > 1) bag.errors.add(`feedback page: the cards are cut off on the right by ${cut} px on a phone`);
        // Today's Shooting Stars, played alone. Only opened, not answered.
        await page.goto(`${BASE}/daily`, { waitUntil: "domcontentloaded" });
        await has(page, ".daily-prompt-card, .daily-prompt");
        await has(page, "#daily-answer");
        await checkWidth(page, "daily page", bag.errors);
        await shot(page, "daily-phone");
      }
    } catch (e) {
      bag.errors.add(`${label}: ${why(e)}`);
      entry.screenshot = await shot(page, `front-${label}-failed`);
    }
    finish(entry, bag);
    report.problems.push(...entry.errors.map((e) => `front page: ${e}`));
    report.pages.push(entry);
    await page.context().close();
  }

  // The address people reach from a search engine.
  for (const id of games) {
    const res = await fetch(`${BASE}/game/${id}`, { signal: AbortSignal.timeout(20000) }).catch((e) => ({ status: e.message }));
    const entry = { page: `/game/${id}`, ok: res.status === 200, errors: res.status === 200 ? [] : [`answered ${res.status}`] };
    if (!entry.ok) report.problems.push(`/game/${id}: answered ${res.status}`);
    report.pages.push(entry);
  }
  return games;
}

function finish(entry, bag) {
  entry.errors = [...bag.errors];
  entry.ok = entry.errors.length === 0;
  for (const o of bag.outside) if (!report.notes.includes(o)) report.notes.push(o);
}

/** With --repo <checkout of the live version>: ask for every flag picture and song clip in the question banks. */
async function checkMedia(repo) {
  const read = (f) => fs.readFileSync(path.join(repo, "server", f), "utf8");
  const clips = [...new Set(read("melody_bank.py").match(/https:\/\/[^"'\s]+\.m4a/g) || [])];
  const flags = [...read("flag_bank.py").matchAll(/^ {4}\("([a-z]{2})", "/gm)].map((m) => `https://flagcdn.com/w640/${m[1]}.png`);
  if (clips.length < 50 || flags.length < 100) report.problems.push(`media: found only ${clips.length} clips and ${flags.length} flags in the banks, so this check needs an update`);
  const todo = [...flags, ...clips];
  const ask = (url) => fetch(url, { method: "HEAD", signal: AbortSignal.timeout(15000) }).then((r) => (r.ok ? "" : `answered ${r.status}`), (e) => e.cause?.code || e.message);
  const bad = [];
  await Promise.all([1, 2, 3, 4].map(async () => {
    while (todo.length) {
      const url = todo.shift();
      const result = (await ask(url)) && (await ask(url));
      if (result) bad.push(`${url} ${result}`);
    }
  }));
  report.media = { flags: flags.length, clips: clips.length, bad };
  report.problems.push(...bad.map((b) => `media: ${b}`));
  console.log(`media: ${flags.length} flags and ${clips.length} song clips asked for, ${bad.length} missing`);
}

// ---------------------------------------------------------------- games

const all = (pages, fn) => Promise.all(pages.map(fn));
const answerAll = async (phones, words) => {
  await all(phones, async (p, i) => {
    await p.fill("#answer-input", words[i % words.length]);
    await p.click("#answer-form button[type=submit]");
  });
};
/** The round moves on by itself once everyone answered. If it doesn't, press the host's button. */
const untilHost = async (host, selector) => {
  await has(host, selector, { timeout: 6000 }).catch(async () => {
    await host.click("#btn-reveal-now");
    await has(host, selector);
  });
};
const award = async (host, phones) => {
  await untilHost(host, "#btn-lock-scores");
  await host.click("#btn-lock-scores");
  await has(host, "#btn-next-round, .winner-title");
  await all(phones, (p) => p.getByText(/Scoreboard|Leaderboard/i).first().waitFor());
};

const PLAY = {
  async "blank-slate"(host, phones) {
    await answerAll(phones, ["chai", "chai"]);
    await award(host, phones);
  },
  async "prompt-vote"(host, phones) {
    await answerAll(phones, ["A sleepy teapot", "Two left shoes", "Monday again"]);
    await untilHost(host, "[data-vote-id]");
    await all(phones, async (p) => p.locator("[data-vote-id]:not([disabled])").first().click());
    // Everyone voted: the votes are counted and shown on the scoreboard, some versions after a reveal.
    await has(host, "#btn-lock-scores, #btn-next-round, .winner-title", { timeout: 6000 }).catch(() => host.click("#btn-reveal-now"));
    await has(host, "#btn-lock-scores, #btn-next-round, .winner-title");
    if (await host.locator("#btn-lock-scores").count()) await host.click("#btn-lock-scores");
    await has(host, "#btn-next-round, .winner-title");
  },
  async trivia(host, phones, game) {
    if (game === "melody-movie-maestro") {
      await has(host, "#btn-host-audio-play");
      if (await phones[0].locator("#btn-host-audio-play").count()) throw new Error("a phone shows the song player that belongs on the host screen");
      await host.click("#btn-host-audio-play");
      await host.locator("#host-audio-status", { hasText: /Playing on (the )?Host screen/i }).waitFor().catch(() => {
        throw new Error("the song clip does not play on the host screen");
      });
    }
    if (game === "flag-quest") {
      // If the picture does not load, the site falls back to an emoji, which many computers cannot draw.
      await all([host, ...phones], (p) =>
        p.waitForFunction(() => document.querySelector(".flag-display img")?.naturalWidth > 0).catch(() => {
          throw new Error(`the flag picture does not load on ${p.label}`);
        })
      );
    }
    await all(phones, (p, i) => p.locator("button[data-trivia-idx]").nth(i).click());
    await award(host, phones);
  },
  async starshot(host, phones) {
    await answerAll(phones, ["apple", "tiger"]);
    await untilHost(host, "#starshot-canvas");
    await has(host, "#btn-lock-scores");
    await award(host, phones);
  },
  async codenames(host, phones) {
    const key = await phones[0].locator(".cn-card.cn-key").count();
    if (key !== 25) throw new Error(`the Spymaster sees ${key} coloured cards instead of 25`);
    for (const p of [host, phones[1], phones[3]]) {
      if (await p.locator(".cn-card.cn-key").count()) throw new Error(`${p.label} can see the Spymaster's key`);
    }
    // Whichever team starts, its Spymaster gets the clue form.
    const redStarts = await phones[0].locator("#cn-clue-form").count();
    const [spy, guesser, team] = redStarts ? [phones[0], phones[1], "red"] : [phones[2], phones[3], "blue"];
    await has(spy, "#cn-clue-form");
    const index = await spy.locator(`.cn-card.cn-key-${team}`).first().getAttribute("data-cn-idx");
    await spy.fill("#cn-clue-word", "zigzag");
    await spy.selectOption("#cn-clue-count", "1");
    await spy.click("#cn-clue-form button[type=submit]");
    await has(guesser, ".cn-active-clue-word");
    const card = guesser.locator(`.cn-card.cn-clickable[data-cn-idx="${index}"]`);
    await card.click();
    await card.click();
    await all([host, ...phones], (p) => has(p, `.cn-card.cn-revealed.cn-role-${team}[data-cn-idx="${index}"]`));
  },
  async "most-likely"(host, phones) {
    // Two votes for the same player, so there is a clear winner.
    await all(phones, (p, i) => p.locator("[data-ml-pick]").nth(i < 2 ? 0 : 1).click());
    await has(host, ".ml-totals", { timeout: 6000 }).catch(() => host.click("#btn-reveal-now"));
    await all([host, ...phones], (p) => has(p, ".ml-total-top"));
    await has(host, "#btn-next-round, #btn-lock-scores");
  },
  async "keep-one"(host, phones) {
    // Step 1: each player shows two numbers.
    await all(phones, async (p, i) => {
      await p.locator("[data-ko-card]").nth(i).click();
      await p.locator("[data-ko-card]").nth(i + 1).click();
      await p.click("#btn-ko-show");
    });
    // Step 2: each player secretly keeps one of their two shown numbers.
    await all(phones, async (p, i) => {
      await has(p, "[data-ko-keep]");
      await p.locator("[data-ko-keep]").nth(i % 2).click();
      await p.click("#btn-ko-keep");
    });
    await has(host, "#btn-next-round, #btn-lock-scores, .winner-title", { timeout: 6000 }).catch(() => host.click("#btn-reveal-now"));
    await has(host, "#btn-next-round, #btn-lock-scores, .winner-title");
  },
  async "mind-dial"(host, phones) {
    await host.getByText("sees the secret spot").first().waitFor();
    const givers = await all(phones, (p) => p.locator("#md-clue-form").count());
    if (givers.filter(Boolean).length !== 1) throw new Error(`${givers.filter(Boolean).length} players were asked for the clue`);
    const giver = phones[givers.findIndex(Boolean)];
    if (!(await giver.locator(".md-zones").count())) throw new Error("the clue giver does not see the secret spot");
    for (const p of [host, ...phones]) {
      if (p !== giver && (await p.locator(".md-zones").count())) throw new Error(`${p.label} can see the secret spot`);
    }
    await giver.fill("#md-clue-input", "warm chai");
    await giver.click("#md-clue-form button[type=submit]");
    await all(phones.filter((p) => p !== giver), async (p, i) => {
      // Drag the dial with the finger, then lock it in.
      const box = await p.locator("#md-dial").boundingBox();
      await p.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.4);
      await p.mouse.down();
      await p.mouse.move(box.x + box.width * (i ? 0.7 : 0.3), box.y + box.height * 0.4, { steps: 4 });
      await p.mouse.up();
      const at = Number(await p.locator("#md-dial").getAttribute("aria-valuenow"));
      if (at === 50) throw new Error(`the dial does not move on ${p.label}`);
      await p.click("#btn-md-lock");
    });
    await has(host, ".md-summary", { timeout: 6000 }).catch(() => host.click("#btn-md-reveal"));
    await all([host, ...phones], (p) => has(p, ".md-summary"));
    await has(host, "#btn-md-next");
    // The colored spot is uncovered by a short animation. Wait for it, so the pictures show the result.
    await all([host, ...phones], async (p) => {
      await p.evaluate(() => Promise.all(document.querySelector("#md-main").getAnimations({ subtree: true }).map((a) => a.finished.catch(() => {}))));
      if (!(await p.locator(".md-summary").evaluate((e) => getComputedStyle(e.parentElement).opacity === "1"))) throw new Error(`the result stays hidden on ${p.label}`);
    });
  },
  async "hidden-artist"(host, phones, game, snap) {
    let artist;
    for (let n = 0; n < 40 && !artist; n++) {
      for (const p of phones) if (await p.locator("[data-ha-pick]").count()) artist = p;
      if (!artist) await host.waitForTimeout(200);
    }
    if (!artist) throw new Error("no phone was asked to choose a word to draw");
    const others = phones.filter((p) => p !== artist);
    for (const p of [host, ...others]) if (await p.locator("[data-ha-pick]").count()) throw new Error(`${p.label} can see the words to choose from`);
    await snap("choose-artist", artist);
    await artist.locator("[data-ha-pick]").first().click();
    await has(artist, ".ha-canvas-artist");
    const word = (await artist.locator(".ha-clue-word strong").textContent()).trim();
    await all([host, ...others], (p) => has(p, "#ha-canvas"));
    for (const p of [host, ...others]) {
      if ((await p.locator("#ha-main").innerText()).toLowerCase().includes(word.toLowerCase())) throw new Error(`${p.label} can see the secret word`);
    }
    // Draw a line and look for it on every other screen.
    const ink = (p) => p.evaluate(() => {
      const c = document.querySelector("#ha-canvas");
      const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 128 && d[i] + d[i + 1] + d[i + 2] < 600) n++;
      return n;
    });
    const blank = await all([host, ...others], ink);
    await artist.locator("#ha-canvas").scrollIntoViewIfNeeded();
    const box = await artist.locator("#ha-canvas").boundingBox();
    await artist.mouse.move(box.x + box.width * 0.2, box.y + box.height * 0.3);
    await artist.mouse.down();
    for (const [x, y] of [[0.8, 0.3], [0.8, 0.7], [0.2, 0.7], [0.2, 0.3]]) await artist.mouse.move(box.x + box.width * x, box.y + box.height * y, { steps: 8 });
    await artist.mouse.up();
    await all([host, ...others], async (p, i) => {
      for (let n = 0; n < 30; n++) {
        if ((await ink(p)) > blank[i] + 200) return;
        await p.waitForTimeout(200);
      }
      throw new Error(`the drawing does not show on ${p.label}`);
    });
    await snap("draw-artist", artist);
    await snap("draw-guesser", others[0]);
    await snap("draw-host", host);
    await checkWidth(artist, "drawing screen", { add: (m) => { throw new Error(m); } });
    await all(others, async (p) => {
      await p.fill("#ha-guess-input", word);
      await p.press("#ha-guess-input", "Enter");
    });
    await all([host, ...phones], (p) => has(p, ".ha-reveal-word"));
    if (!(await host.locator("#ha-main").innerText()).toLowerCase().includes(word.toLowerCase())) throw new Error("the host screen does not show the word after the round");
    const gained = ((await host.locator("#ha-side").innerText()).match(/\+\d/g) || []).length;
    if (gained < phones.length) throw new Error(`only ${gained} of ${phones.length} players got points for right guesses`);
    await has(host, "#btn-ha-next");
  },
  async imposter(host, phones) {
    await all(phones, (p) => has(p, ".imp-private-card"));
    if (await host.locator(".imp-private-card").count()) throw new Error("the host screen shows a private card");
    const imposters = (await all(phones, (p) => p.locator(".is-imposter-text").count())).filter(Boolean).length;
    if (imposters !== 1) throw new Error(`${imposters} players were told they are the imposter`);
    for (const [i, p] of phones.entries()) {
      await p.fill("#imp-clue-input", ["warm", "round", "sweet"][i]);
      await p.click("#imp-clue-form button[type=submit]");
    }
    await all([host], (p) => p.locator(".imp-clue-pill").nth(2).waitFor());
    await host.click("#imp-start-vote-btn");
    await all(phones, async (p, i) => {
      const target = p.locator("[data-imp-vote-id]:not([disabled])").nth(i % 2);
      await target.click();
    });
    await has(host, ".imp-result-card, .imp-lastchance-card", { timeout: 6000 }).catch(() => host.click("#imp-finish-vote-btn"));
    await has(host, ".imp-result-card, .imp-lastchance-card");
    if (await host.locator("#imp-skip-guess-btn").count()) await host.click("#imp-skip-guess-btn");
    await all([host, ...phones], (p) => has(p, ".imp-result-card"));
  },
  async "hold-the-clock"(host, phones) {
    await all(phones, async (p, i) => {
      if (i === 0) {
        await p.click("#btn-htc-mode");
        await p.click("#btn-htc-hold");
        await p.waitForTimeout(350);
        await p.click("#btn-htc-hold");
      } else {
        await p.click("#btn-htc-sitout");
      }
    });
    await has(host, "#btn-htc-next, .winner-title", { timeout: 6000 }).catch(() => host.click("#btn-htc-end-round"));
    await has(host, "#btn-htc-next, .winner-title");
  },
  async "two-thirds"(host, phones) {
    await all(phones, async (p, i) => {
      if (i > 0) await p.locator('[data-tt-step="5"]').click();
      await p.click("#btn-tt-lock");
    });
    await has(host, "#btn-tt-next, .winner-title", { timeout: 6000 }).catch(() => host.click("#btn-tt-reveal"));
    await has(host, "#btn-tt-next, .winner-title");
  },
  async "tipping-point"(host, phones) {
    const plats = ["A", "B", "C"];
    await all(phones, async (p, i) => {
      await p.click(`[data-tp-platform="${plats[i % plats.length]}"]`);
      await p.click(`[data-tp-weight="${(i % 3) + 1}"]`);
      await p.click("#btn-tp-drop");
    });
    await has(host, "#btn-tp-next, .winner-title", { timeout: 6000 }).catch(() => host.click("#btn-tp-reveal"));
    await has(host, "#btn-tp-next, .winner-title");
  },
  async "cube-count"(host, phones) {
    await all([host, ...phones], (p) => has(p, ".cube-stack polygon"));
    await all(phones, async (p, i) => {
      await p.click('[data-cube-digit="1"]');
      await p.click(`[data-cube-digit="${i + 1}"]`);
      await p.click('#cube-guess-form button[type="submit"]');
    });
    await has(host, "#cube-next, .winner-title", { timeout: 6000 }).catch(() => host.click("#cube-reveal"));
    await all([host, ...phones], (p) => has(p, ".cube-heights"));
    await has(host, "#cube-next, .winner-title");
  },
};

const START_BUTTON = "#btn-start-game, #cn-start-btn, #imp-start-btn";

async function playGame(browser, game) {
  const bag = newBag();
  const entry = { game, ok: false, screenshots: [] };
  const started = Date.now();
  const phones = [];
  const host = await openDevice(browser, "host screen", { viewport: { width: 1366, height: 850 }, colorScheme: "light" }, bag);
  let step = "opening the front page";
  let code = "";
  try {
    await host.goto(`${BASE}/?${LABEL}`, { waitUntil: "domcontentloaded", timeout: 30000 });
    const button = host.locator(`[data-play-game="${game}"]`).first();
    await button.waitFor();
    const template = await button.getAttribute("data-game-template");
    entry.template = template;
    if (!PLAY[template]) throw new Error(`this check does not know how to play a "${template}" game yet`);

    step = "creating a room";
    await button.click();
    await has(host, ".host-lobby-code");
    code = (host.url().match(/\/room\/([A-Za-z0-9]{4,6})/) || [])[1] || "";
    if (!code) code = ((await host.locator("#room-pill").textContent()) || "").replace(/ROOM/i, "").trim();
    if (!/^[A-Z0-9]{4,6}$/i.test(code)) throw new Error("the host screen shows no room code");
    entry.room = code;
    if (!(await host.locator("#view-root svg").count())) bag.errors.add("host screen: the QR code is missing");

    step = "joining on the phones";
    for (let i = 0; i < (PHONES[game] || 2); i++) {
      const phone = await openDevice(
        browser,
        `phone ${i + 1}`,
        { ...devices[i % 2 ? "Pixel 7" : "iPhone 13"], defaultBrowserType: undefined, colorScheme: i % 2 ? "dark" : "light" },
        bag
      );
      phones.push(phone);
      // The invite link, as the QR code opens it.
      await phone.goto(`${BASE}/room/${code}?${LABEL}`, { waitUntil: "domcontentloaded", timeout: 30000 });
      await phone.fill("#join-name", NAMES[i]);
      await phone.click("#btn-join-submit");
      await phone.locator("#btn-leave:not(.hidden)").waitFor();
      await host.getByText(NAMES[i], { exact: false }).first().waitFor();
    }

    step = "setting up the lobby";
    if (template === "starshot") {
      // Built-in answers only: no paid fact-check for a test.
      await host.click("#host-lobby-settings > summary");
      await host.click('[data-live-val="false"]');
      await has(host, '[data-live-val="false"].active');
    }
    if (template === "codenames") {
      const roles = [["red", "spymaster"], ["red", "operative"], ["blue", "spymaster"], ["blue", "operative"]];
      for (const [i, [team, role]] of roles.entries()) {
        const b = `[data-cn-team="${team}"][data-cn-role="${role}"]`;
        await phones[i].click(b);
        await has(phones[i], `${b}.btn-${team}-solid`);
      }
    }
    await checkWidth(phones[0], "lobby", bag.errors);
    entry.screenshots.push(await shot(host, `${game}-1-lobby-host`));

    step = "starting the game";
    await host.locator(START_BUTTON).first().click();
    await all([host, ...phones], (p) => p.locator(START_BUTTON).first().waitFor({ state: "detached" }));
    await has(
      phones[0],
      "#answer-input, [data-trivia-idx], .cn-card, .imp-private-card, [data-ml-pick], .md-dial, [data-ha-pick], .ha-canvas, #ha-main, [data-ko-card], #btn-htc-hold, #btn-tt-lock, [data-tp-platform], #cube-guess"
    );
    await checkWidth(phones[0], "game screen", bag.errors);
    // Give a flag time to arrive before the picture is taken; the round itself fails if it never does.
    if (game === "flag-quest") await host.waitForFunction(() => document.querySelector(".flag-display img")?.naturalWidth > 0).catch(() => {});
    entry.screenshots.push(await shot(host, `${game}-2-round-host`), await shot(phones[0], `${game}-2-round-phone`));

    step = "playing a round";
    await PLAY[template](host, phones, game, async (name, p) => entry.screenshots.push(await shot(p, `${game}-2-${name}`)));
    await checkWidth(phones[0], "result screen", bag.errors);
    entry.screenshots.push(await shot(host, `${game}-3-result-host`), await shot(phones[0], `${game}-3-result-phone`));
  } catch (e) {
    bag.errors.add(`stopped while ${step}: ${why(e)}`);
    for (const p of [host, ...phones]) entry.screenshots.push(await shot(p, `${game}-failed-${p.label.replace(/ /g, "-")}`));
  } finally {
    // Leave through the app, so no room or player stays behind.
    for (const p of [...phones, host]) {
      try {
        if (await p.locator("#btn-leave:not(.hidden)").count()) {
          await p.click("#btn-leave", { timeout: 4000 });
          await p.click("#btn-confirm-leave", { timeout: 4000 });
          await has(p, "[data-play-game]", { timeout: 6000 });
        }
      } catch (e) {
        bag.errors.add(`${p.label}: could not leave the room: ${why(e)}`);
      }
      await p.context().close().catch(() => {});
    }
  }
  if (code) {
    const res = await fetch(`${BASE}/api/room/preview?code=${code}`, { signal: AbortSignal.timeout(20000) }).then((r) => r.json()).catch(() => null);
    // An empty room is dropped by the site itself after at most 4 quiet hours. A player must not stay.
    if (res && res.exists && res.playerCount > 0) bag.errors.add(`room ${code} still has ${res.playerCount} test player(s) in it`);
  }
  entry.seconds = secs(started);
  finish(entry, bag);
  return entry;
}

/** Tries a failed game once more, so a short network hiccup is not reported as a broken game. */
async function playWithRetry(browser, game) {
  let entry = await playGame(browser, game);
  if (!entry.ok) {
    const first = entry.errors;
    entry = { ...(await playGame(browser, game)), tries: 2, firstErrors: first };
    if (entry.ok) report.notes.push(`${game} failed once and passed on the second try: ${first.join("; ")}`);
    else report.problems.push(...entry.errors.map((e) => `${game}: ${e}`));
  }
  console.log(`${entry.ok ? "ok  " : "FAIL"} ${game} (${entry.seconds}s)${entry.tries ? " after 2 tries" : ""}`);
  return entry;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  try {
    report.healthBefore = await health();
  } catch (e) {
    report.problems.push(`The site did not answer: ${e.message}`);
  }
  const h = report.healthBefore;
  if (h) {
    if (h.status !== "ok") report.problems.push(`The site reports status "${h.status}"`);
  }

  const browser = await chromium.launch();
  try {
    const published = await checkPages(browser);
    if (arg("repo", "")) await checkMedia(path.resolve(arg("repo", "")));
    const listed = await fetch(`${BASE}/api/arcade/games`).then((r) => r.json()).then((d) => (d.games || d).map((g) => g.id)).catch(() => []);
    for (const id of listed) if (!published.includes(id)) report.problems.push(`${id} is published but has no card on the front page`);
    if (!published.length) report.problems.push("The front page shows no games");
    const queue = published.filter((g) => !ONLY.length || ONLY.includes(g));
    // One at a time. Several at once made the live connections slow and gave false alarms.
    for (const game of queue) report.games.push(await playWithRetry(browser, game));
  } finally {
    await browser.close();
  }
  report.healthAfter = await health().catch(() => null);
  if (h && report.healthAfter && h.revision !== report.healthAfter.revision) report.notes.push("A new version went live during the check");
  report.finishedAt = new Date().toISOString();
  report.ok = report.problems.length === 0;
  fs.writeFileSync(path.join(OUT, "report.json"), JSON.stringify(report, null, 2));
  console.log(report.ok ? "\nAll good." : `\n${report.problems.length} problem(s):\n- ${report.problems.join("\n- ")}`);
  if (report.notes.length) console.log(`Notes:\n- ${report.notes.join("\n- ")}`);
  console.log(`Report: ${path.join(OUT, "report.json")}`);
  process.exit(report.ok ? 0 : 1);
})().catch((e) => {
  console.error("The check itself could not run:", e);
  process.exit(2);
});
