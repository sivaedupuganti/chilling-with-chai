import unittest

from tests.frontend import CSS, INDEX_HTML, JS, PUBLIC


class TestMobileUiIssue45(unittest.TestCase):
    def setUp(self):
        self.app_js = JS
        self.feedback_js = (PUBLIC / "feedback.js").read_text(encoding="utf-8")
        self.styles_css = CSS

    def test_lobby_grid_distinguishes_host_and_player(self):
        self.assertIn(
            'class="lobby-grid ${room.isHost ? "lobby-grid--host" : "lobby-grid--player"}"',
            self.app_js,
        )

    def test_mobile_player_lobby_prioritizes_main_cta_above_qr(self):
        self.assertIn(".lobby-grid--player .lobby-main", self.styles_css)
        self.assertIn("order: -1;", self.styles_css)

    def test_mobile_inputs_contained_and_16px_for_ios_safari(self):
        self.assertIn("box-sizing: border-box;", self.styles_css)
        self.assertIn("min-width: 0;", self.styles_css)
        self.assertIn("font-size: 16px;", self.styles_css)
        self.assertIn(".fb-single-input", self.styles_css)
        self.assertIn("overflow-anchor: none;", self.styles_css)

    def test_mobile_share_link_actions_use_two_column_grid(self):
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr));", self.styles_css)

    def test_feedback_similar_check_avoids_typing_jitter(self):
        self.assertNotIn("Checking similar open requests…", self.feedback_js)
        self.assertIn("slot.dataset.renderedHtml !== nextHtml", self.feedback_js)
        self.assertIn("}, 450);", self.feedback_js)

    def test_codenames_lobby_prevents_horizontal_overflow_on_mobile(self):
        self.assertIn(
            'class="cn-lobby ${room.isHost ? "cn-lobby--host" : "cn-lobby--player"}"',
            self.app_js,
        )
        self.assertIn(".cn-lobby-top > *", self.styles_css)
        self.assertIn("grid-template-columns: minmax(0, 1fr);", self.styles_css)
        self.assertIn(".cn-lobby--player .cn-header-card", self.styles_css)
        self.assertIn(".join-url-pill-btn", self.styles_css)
        self.assertIn("overflow-x: clip;", self.styles_css)

    def test_styles_cache_buster_bumped(self):
        import re
        m = re.search(r"/styles\.css\?v=(\d+)", INDEX_HTML)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 24)


if __name__ == "__main__":
    unittest.main()
