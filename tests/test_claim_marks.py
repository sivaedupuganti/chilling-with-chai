"""A claim mark counts only at the start of a trusted comment, never in quoted or added text."""

import unittest
from unittest.mock import patch

from scripts import release_support


def _comment(number, body):
    return {"id": number, "body": body, "author_association": "OWNER", "user": {"login": "someone"}}


class TestClaimMarks(unittest.TestCase):
    def _active(self, *bodies):
        comments = [_comment(i, body) for i, body in enumerate(bodies, 1)]
        with patch.object(release_support, "list_comments", return_value=comments):
            return [c["id"] for c in release_support._active_claim_comments("o/r", 1)]

    def test_marks_count_at_the_start(self):
        self.assertEqual(self._active("<!-- claim:amy -->\nClaimed by @amy."), [1])
        self.assertEqual(self._active("<!-- claim:amy -->\nClaimed.", "<!-- claim-released -->\n@amy released."), [])

    def test_marks_inside_a_comment_do_nothing(self):
        self.assertEqual(self._active("<!-- claim:amy -->\nClaimed.", "Note: <!-- claim-released -->"), [1])
        self.assertEqual(self._active("Note: <!-- claim:bob -->"), [])


if __name__ == "__main__":
    unittest.main()
