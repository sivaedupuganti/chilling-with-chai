import re
import unittest

from tests.frontend import PUBLIC

FEEDBACK_CSS = (PUBLIC / "feedback.css").read_text(encoding="utf-8")
FEEDBACK_JS = (PUBLIC / "feedback.js").read_text(encoding="utf-8")


class TestFeedbackPage(unittest.TestCase):
    def test_a_long_web_address_cannot_stretch_the_page(self):
        """Issue #279: a 1fr column grows to its longest word and pushed the send button off phones."""
        tracks = re.findall(r"\.fb-hub-grid \{[^}]*?grid-template-columns: ([^;]+);", FEEDBACK_CSS)
        self.assertEqual(len(tracks), 2)
        for track in tracks:
            self.assertTrue(track.endswith("minmax(0, 1fr)"), track)
        self.assertRegex(FEEDBACK_CSS, r"\.fb-issue-body \{[^}]*overflow-wrap: anywhere;")

    def test_the_send_button_always_sends_and_looks_like_the_main_action(self):
        """Issue #376."""
        self.assertIn('class="btn btn-gold fb-submit-btn"', FEEDBACK_JS)
        self.assertNotIn("btn-primary", FEEDBACK_JS)
        self.assertNotIn("Upvote Matching Ask", FEEDBACK_JS)
        self.assertIn("askFirst: true", FEEDBACK_JS)
        self.assertIn('data.action === "similar_found"', FEEDBACK_JS)

    def test_a_note_leaves_the_box_only_when_it_was_saved(self):
        self.assertIn("if (note && !data.noteSaved)", FEEDBACK_JS)

    def test_no_page_promises_automatic_upvotes(self):
        for path in list(PUBLIC.glob("*.js")) + [PUBLIC / "index.html"]:
            self.assertNotIn("upvoted automatically", path.read_text(encoding="utf-8"), path.name)

    def test_buttons_use_the_site_font(self):
        self.assertRegex(
            FEEDBACK_CSS,
            r"\.fb-hub-view button,\s*\.fb-drawer-wrap button \{\s*font-family: var\(--font-body\);",
        )


if __name__ == "__main__":
    unittest.main()
