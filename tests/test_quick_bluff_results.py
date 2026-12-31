"""Quick Bluff: the result screens show each answer, its writer and its votes."""

import json
import re
import shutil
import subprocess
import unittest

from tests.frontend import JS


def render(entries, players):
    source = re.search(r"^function renderVoteResults\(room\) \{.*?^\}", JS, re.M | re.S).group(0)
    script = "const esc = (v) => String(v).replace(/</g, '&lt;');\n" + source
    script += f"\nprocess.stdout.write(JSON.stringify(renderVoteResults({json.dumps({'voteEntries': entries, 'players': players})})));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestQuickBluffResults(unittest.TestCase):
    PLAYERS = [{"id": "a", "name": "Asha", "color": "#000"}, {"id": "b", "name": "Ben", "color": "#000"}]

    def test_winner_comes_first_with_writer_votes_and_points(self):
        results = render(
            [{"playerId": "a", "text": "Socks", "votes": 0}, {"playerId": "b", "text": "<b>llama", "votes": 2}],
            self.PLAYERS,
        )
        self.assertIn("2 votes · +4", results["winners"])
        self.assertIn("<strong>Ben</strong>", results["winners"])
        self.assertIn("&lt;b>llama", results["winners"])
        self.assertNotIn("Socks", results["winners"])
        self.assertIn("Socks", results["others"])
        self.assertIn("Other answers (1)", results["others"])

    def test_tied_winners_stay_together_without_an_empty_disclosure(self):
        results = render(
            [{"playerId": "a", "text": "Socks", "votes": 1}, {"playerId": "b", "text": "Llama", "votes": 1}],
            self.PLAYERS,
        )
        self.assertEqual(results["winners"].count("qb-result-badge"), 2)
        self.assertIn("Socks", results["winners"])
        self.assertIn("Llama", results["winners"])
        self.assertEqual(results["others"], "")

    def test_a_full_room_tie_keeps_every_winner_in_a_keyboard_focusable_list(self):
        players = [{"id": str(i), "name": f"Player {i}"} for i in range(40)]
        entries = [{"playerId": str(i), "text": f"Answer {i}", "votes": 1} for i in range(40)]
        results = render(entries, players)

        self.assertIn('id="qb-winner-list"', results["winners"])
        self.assertIn('tabindex="0" aria-label="Round winners"', results["winners"])
        self.assertEqual(results["winners"].count("qb-result-badge"), 40)
        self.assertIn("<strong>Player 39</strong>", results["winners"])
        self.assertEqual(results["others"], "")

    def test_a_round_without_votes_says_so(self):
        results = render([{"playerId": "a", "text": "Socks", "votes": 0}], self.PLAYERS)
        self.assertIn("No votes this round", results["winners"])
        self.assertNotIn("qb-result-badge", results["winners"])
        self.assertIn(">Answers (1)</summary>", results["others"])


if __name__ == "__main__":
    unittest.main()
