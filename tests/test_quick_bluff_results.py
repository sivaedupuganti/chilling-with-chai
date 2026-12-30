"""Quick Bluff: the result screens show each answer, its writer and its votes."""

import unittest

from tests.frontend import JS


class TestQuickBluffResults(unittest.TestCase):
    def test_scored_and_finished_screens_render_vote_results(self):
        self.assertIn('if (room.template === "prompt-vote") return renderQuickBluffScored(room);', JS)
        self.assertIn('room.template === "prompt-vote" ? renderVoteResults(room) : ""', JS)


if __name__ == "__main__":
    unittest.main()
