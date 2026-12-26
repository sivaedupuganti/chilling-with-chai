import pathlib
import re
import shutil
import subprocess
import unittest


ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = ROOT / "public" / "app.js"
STYLES_CSS = ROOT / "public" / "styles.css"


class CodenamesTwoTapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_js = APP_JS.read_text(encoding="utf-8")
        cls.styles_css = STYLES_CSS.read_text(encoding="utf-8")

    def test_app_js_has_twotap_confirmation_contract(self):
        self.assertIn("cnPendingGuess", self.app_js)
        self.assertIn("buildCnContextKey", self.app_js)
        self.assertIn("cn-pending-confirm", self.app_js)
        self.assertIn("Tap again to reveal", self.app_js)
        self.assertIn("ensureCnDismissListeners", self.app_js)
        self.assertIn('e.key === "Escape"', self.app_js)
        self.assertIn('closest(".cn-card.cn-clickable")', self.app_js)
        self.assertIn('aria-pressed', self.app_js)

    def test_styles_css_has_light_and_dark_twotap_styles(self):
        self.assertIn(".cn-card.cn-pending-confirm", self.styles_css)
        self.assertIn(".cn-confirm-pill", self.styles_css)
        self.assertIn(".cn-card.cn-pending-confirm .cn-confirm-pill", self.styles_css)
        self.assertIn('html[data-theme="dark"] .cn-card.cn-hidden.cn-pending-confirm', self.styles_css)
        self.assertIn('html[data-theme="dark"] .cn-confirm-pill', self.styles_css)

    def test_app_js_valid_syntax_and_twotap_behavior(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available for JS execution check")

        # 1. Full file syntax check
        chk = subprocess.run([node, "--check", str(APP_JS)], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, f"public/app.js syntax error: {chk.stderr}")

        # 2. Extract the Codenames pending-guess helpers + renderCodenamesPlay + bindCodenamesEvents
        start_match = re.search(r"^\s*const cnPendingGuess = \{", self.app_js, re.MULTILINE)
        end_match = re.search(r"^\s*// --- Clean URL Router", self.app_js, re.MULTILINE)
        self.assertIsNotNone(start_match, "Could not locate cnPendingGuess in public/app.js")
        self.assertIsNotNone(end_match, "Could not locate end of Codenames section in public/app.js")
        cn_slice = self.app_js[start_match.start() : end_match.start()]

        harness = r"""
const assert = require("assert");

// Minimal DOM & globals mock for Codenames two-tap verification
const docListeners = { click: [], keydown: [] };
let cardButtons = [];
const sentActions = [];

function makeClassList(initial) {
  const set = new Set(initial);
  return {
    contains: (c) => set.has(c),
    add: (c) => set.add(c),
    remove: (c) => set.delete(c),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) set.add(c); else set.delete(c);
      return Boolean(force);
    },
  };
}

function parseBoardButtons(html) {
  const btns = [];
  const re = /<button\b([^>]*)>([\s\S]*?)<\/button>/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    const attrsStr = m[1];
    if (!attrsStr.includes("data-cn-idx=")) continue;
    const getAttr = (name) => {
      const am = new RegExp(name + '="([^"]*)"').exec(attrsStr);
      return am ? am[1] : "";
    };
    const classes = getAttr("class").split(/\s+/).filter(Boolean);
    const attrs = {
      "aria-label": getAttr("aria-label"),
      "aria-pressed": getAttr("aria-pressed"),
    };
    const listeners = {};
    const btn = {
      dataset: {
        cnIdx: getAttr("data-cn-idx"),
        cnBaseLabel: getAttr("data-cn-base-label"),
      },
      classList: makeClassList(classes),
      getAttribute: (k) => attrs[k] || "",
      setAttribute: (k, v) => { attrs[k] = String(v); },
      addEventListener: (ev, fn) => { (listeners[ev] ||= []).push(fn); },
      closest: (sel) => (sel === ".cn-card.cn-clickable" && btn.classList.contains("cn-clickable") ? btn : null),
      async click() {
        for (const fn of (listeners.click || [])) await fn({ target: btn });
        for (const fn of docListeners.click) fn({ target: btn });
      },
    };
    btns.push(btn);
  }
  return btns;
}

const document = {
  querySelectorAll: (sel) => {
    if (sel === ".cn-card[data-cn-idx]" || sel === ".cn-card") return cardButtons;
    if (sel === ".cn-card.cn-clickable") return cardButtons.filter((b) => b.classList.contains("cn-clickable"));
    return [];
  },
  getElementById: () => null,
  addEventListener: (ev, fn) => {
    if (docListeners[ev]) docListeners[ev].push(fn);
  },
};

const esc = (s) => String(s ?? "");
const getMe = () => ({ id: "p1", team: "red" });
const bindShareLinkEvents = () => {};
const bindHostJoinForm = () => {};
const showToast = () => {};
async function sendAction(payload) {
  sentActions.push(payload);
  return { ok: true };
}

__CN_SLICE__

function makeRoom(overrides = {}) {
  const board = Array.from({ length: 5 }, (_, i) => ({
    index: i,
    word: "WORD" + i,
    revealed: false,
    role: "hidden",
  }));
  return {
    code: "ABCD",
    gameId: "english-codenames",
    phase: overrides.phase || "writing",
    isHost: false,
    isPreview: false,
    codenames: {
      viewerCanSeeKey: false,
      viewerIsSpymaster: false,
      viewerTeam: "red",
      turn: overrides.turn || "red",
      turnPhase: overrides.turnPhase || "guess",
      redRemaining: 9,
      blueRemaining: 8,
      guessesLeft: 2,
      clue: { team: "red", word: "OCEAN", count: 2 },
      board: overrides.board || board,
      log: [],
    },
  };
}

function renderAndBind(room) {
  const html = renderCodenamesPlay(room);
  cardButtons = parseBoardButtons(html);
  bindCodenamesEvents(room);
}

(async () => {
  const room = makeRoom();
  renderAndBind(room);

  // 1. First tap selects card 2 without sending cn_guess
  await cardButtons[2].click();
  assert.strictEqual(sentActions.length, 0, "First tap must not submit cn_guess");
  assert.strictEqual(cardButtons[2].classList.contains("cn-pending-confirm"), true);
  assert.strictEqual(cardButtons[2].getAttribute("aria-pressed"), "true");
  assert.ok(cardButtons[2].getAttribute("aria-label").includes("Tap again to reveal"));

  // 2. Tapping a different card switches selection without sending cn_guess
  await cardButtons[4].click();
  assert.strictEqual(sentActions.length, 0, "Switching card must not submit cn_guess");
  assert.strictEqual(cardButtons[2].classList.contains("cn-pending-confirm"), false);
  assert.strictEqual(cardButtons[4].classList.contains("cn-pending-confirm"), true);

  // 3. Tapping outside cancels pending selection
  for (const fn of docListeners.click) fn({ target: { closest: () => null } });
  assert.strictEqual(cardButtons[4].classList.contains("cn-pending-confirm"), false);
  assert.strictEqual(cardButtons[4].getAttribute("aria-pressed"), "false");

  // 4. Pressing Escape cancels pending selection
  await cardButtons[1].click();
  assert.strictEqual(cardButtons[1].classList.contains("cn-pending-confirm"), true);
  for (const fn of docListeners.keydown) fn({ key: "Escape" });
  assert.strictEqual(cardButtons[1].classList.contains("cn-pending-confirm"), false);

  // 5. Second tap on the same card submits cn_guess once and clears pending state
  await cardButtons[3].click();
  assert.strictEqual(sentActions.length, 0);
  await cardButtons[3].click();
  assert.strictEqual(sentActions.length, 1);
  assert.deepStrictEqual(sentActions[0], { type: "cn_guess", index: 3 });
  assert.strictEqual(cardButtons[3].classList.contains("cn-pending-confirm"), false);

  // 6. SSE update: teammate reveals a card -> pending selection is cleared automatically
  await cardButtons[0].click();
  assert.strictEqual(cardButtons[0].classList.contains("cn-pending-confirm"), true);
  const roomAfterTeammateReveal = makeRoom();
  roomAfterTeammateReveal.codenames.board[1].revealed = true;
  roomAfterTeammateReveal.codenames.board[1].role = "red";
  renderAndBind(roomAfterTeammateReveal);
  assert.strictEqual(cardButtons[0].classList.contains("cn-pending-confirm"), false);

  // 7. SSE update: turn changes -> pending selection is cleared automatically
  await cardButtons[0].click();
  assert.strictEqual(cardButtons[0].classList.contains("cn-pending-confirm"), true);
  renderAndBind(makeRoom({ turn: "blue" }));
  assert.strictEqual(cardButtons[0].classList.contains("cn-pending-confirm"), false);

  // 8. SSE update: phase changes to finished -> pending selection is cleared automatically
  renderAndBind(makeRoom());
  await cardButtons[2].click();
  assert.strictEqual(cardButtons[2].classList.contains("cn-pending-confirm"), true);
  renderAndBind(makeRoom({ phase: "finished" }));
  assert.strictEqual(cardButtons[2].classList.contains("cn-pending-confirm"), false);

  console.log("OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
""".replace("__CN_SLICE__", cn_slice)

        res = subprocess.run([node, "-e", harness], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Two-tap JS harness failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
        self.assertIn("OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
