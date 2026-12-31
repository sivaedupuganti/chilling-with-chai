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
    script += f"\nprocess.stdout.write(renderVoteResults({json.dumps({'voteEntries': entries, 'players': players})}));"
    return subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestQuickBluffResults(unittest.TestCase):
    PLAYERS = [{"id": "a", "name": "Asha", "color": "#000"}, {"id": "b", "name": "Ben", "color": "#000"}]

    def test_winner_comes_first_with_writer_votes_and_points(self):
        html = render(
            [{"playerId": "a", "text": "Socks", "votes": 0}, {"playerId": "b", "text": "<b>llama", "votes": 2}],
            self.PLAYERS,
        )
        self.assertLess(html.index("llama"), html.index("Socks"))
        self.assertIn("2 votes · +4", html)
        self.assertIn("<strong>Ben</strong>", html)
        self.assertNotIn("<b>llama", html)
        self.assertEqual(html.count("qb-result-badge"), 1)

    def test_a_round_without_votes_says_so(self):
        html = render([{"playerId": "a", "text": "Socks", "votes": 0}], self.PLAYERS)
        self.assertIn("No votes this round", html)
        self.assertNotIn("qb-result-badge", html)


if __name__ == "__main__":
    unittest.main()
