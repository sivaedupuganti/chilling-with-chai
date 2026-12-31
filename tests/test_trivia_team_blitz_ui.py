"""Regression tests for Issue #256: Trivia Team Blitz mobile-first layout."""

import shutil
import subprocess
import unittest
from pathlib import Path

from tests.frontend import CSS, JS, PUBLIC

ROOT = Path(__file__).resolve().parent.parent


class TestTriviaTeamBlitzUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.room_js = (PUBLIC / "room.js").read_text(encoding="utf-8")
        cls.trivia_css = (PUBLIC / "trivia.css").read_text(encoding="utf-8")
        cls.js = JS
        cls.css = CSS

    def test_blitz_layout_structure_in_room_js(self):
        writing = self.room_js.split("function renderWriting(", 1)[1].split(
            "function renderVoting(", 1
        )[0]
        self.assertIn("stage-stack--blitz", writing)
        self.assertIn("blitz-hud", writing)
        self.assertIn("blitz-result", writing)
        self.assertIn("Right!", writing)
        self.assertIn("Missed! It was", writing)
        # Extra count line from Team Blitz writing screen must not return.
        self.assertNotIn("lStats.answered", writing)
        # Result block must appear after inputHtml (answers) in the returned template.
        tail = writing.split("return `", 1)[1]
        self.assertLess(tail.index("${inputHtml}"), tail.index("${blitzResultHtml}"))

    def test_blitz_css_keeps_answers_stable_and_wraps_long_text(self):
        self.assertIn(".view-root:has(> .stage-stack--blitz)", self.trivia_css)
        self.assertIn("justify-content: flex-start;", self.trivia_css)
        self.assertIn("min-height: 48px;", self.trivia_css)
        self.assertIn("overflow-wrap: anywhere;", self.trivia_css)
        self.assertIn(".blitz-wait-note", self.trivia_css)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_render_writing_team_blitz_and_solo_sprint_behaviors(self):
        harness = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const publicDir = process.argv[1];
const ctx = {
  assert,
  window: { addEventListener: () => {}, location: { origin: "http://localhost" }, matchMedia: () => ({ matches: false }) },
  document: { getElementById: () => null, querySelectorAll: () => [], addEventListener: () => {}, documentElement: { dataset: {} } },
  localStorage: { getItem: () => null, setItem: () => {} },
  navigator: {},
  console,
  Date, Math, Array, Object, String, Number, Boolean, JSON, Set, Map,
  setInterval: () => 1, clearInterval: () => {}, setTimeout: () => 1, clearTimeout: () => {},
  requestAnimationFrame: () => {},
  renderFlagHtml: () => "",
  renderHostAudioCard: () => "",
  renderCueCard: () => "",
  renderBubbleMultiplayer: () => "",
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(publicDir, "core.js"), "utf8"), ctx);
vm.runInContext(fs.readFileSync(path.join(publicDir, "trivia.js"), "utf8"), ctx);
vm.runInContext(fs.readFileSync(path.join(publicDir, "room.js"), "utf8"), ctx);

vm.runInContext(`
const room = {
  code: "ABCD",
  template: "trivia",
  gameId: "trivia-showdown",
  gameTitle: "Trivia Showdown",
  phase: "writing",
  isHost: true,
  round: 1,
  roundEndsAt: Date.now() + 30000,
  activeTurnTeam: "red",
  teamScores: { red: 4, blue: 2 },
  settings: { teamMode: true, lightningMode: true, scribeMode: true, timerSeconds: 30 },
  currentPrompt: { text: "What phenomenon causes the Northern Lights?", options: ["Moonlight", "Solar wind", "Currents", "Ash"] },
  players: [
    { id: "p1", name: "Alice", team: "red", teamRole: "scribe", color: "#ef4444", locked: false, connected: true },
    { id: "p2", name: "Bob", team: "red", teamRole: "member", color: "#f97316", locked: false, connected: true },
    { id: "p3", name: "Cara", team: "blue", teamRole: "scribe", color: "#3b82f6", locked: false, connected: true },
  ],
  lightningTurnStats: { team: "red", answered: 1, correct: 0, points: 0, streak: 0 },
  lightningLog: [],
};

// Active scribe, Q1 (no result yet)
state.room = room;
state.clientId = "p1";
const q1 = renderWriting(room);
assert.ok(q1.includes("stage-stack--blitz"));
assert.ok(q1.includes("blitz-hud"));
assert.ok(q1.includes("Red Team"));
assert.ok(q1.includes("4 <span class=\\"blitz-score-unit\\">pts</span>"));
assert.ok(q1.includes('id="timer-num"'));
assert.ok(!q1.includes("LOCKED IN"));
assert.ok(!q1.includes("answered"));
assert.ok(!q1.includes("blitz-result"));
assert.ok(q1.includes("data-trivia-idx=\\"3\\""));

// Active scribe after wrong answer: result sits below answers
room.lightningLog = [{ text: "Q0", correct: false, rightAnswer: "Saturn", points: 0, streakBonus: false }];
const q2 = renderWriting(room);
assert.ok(q2.includes("Missed! It was Saturn"));
assert.ok(q2.indexOf("blitz-result") > q2.indexOf("trivia-options"));
assert.ok(!q2.includes("LOCKED IN"));

// Active scribe after right answer
room.lightningLog = [{ text: "Q0", correct: true, rightAnswer: "Gold", points: 3, streakBonus: true }];
const q3 = renderWriting(room);
assert.ok(q3.includes("Right! +3 pts"));
assert.ok(q3.indexOf("blitz-result") > q3.indexOf("trivia-options"));

// Waiting teammate sees scribe name and non-clickable options
state.clientId = "p2";
const mate = renderWriting(room);
assert.ok(mate.includes("Alice"));
assert.ok(!mate.includes("data-trivia-idx"));
assert.ok(!mate.includes("LOCKED IN"));

// Opposing team sees active team + scribe name
state.clientId = "p3";
const opp = renderWriting(room);
assert.ok(opp.includes("Red Team") && opp.includes("Alice"));
assert.ok(!opp.includes("data-trivia-idx"));
assert.ok(!opp.includes("LOCKED IN"));

// Solo Sprint keeps LOCKED IN list and normal layout
const soloRoom = {
  ...room,
  teamScores: null,
  activeTurnTeam: "",
  settings: { teamMode: false, lightningMode: false, scribeMode: false, timerSeconds: 20 },
  lightningLog: [],
};
state.room = soloRoom;
state.clientId = "p1";
const solo = renderWriting(soloRoom);
assert.ok(solo.includes("LOCKED IN"));
assert.ok(!solo.includes("stage-stack--blitz"));
assert.ok(!solo.includes("blitz-hud"));
`, ctx);
"""
        proc = subprocess.run(
            ["node", "-e", harness, str(PUBLIC)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()
