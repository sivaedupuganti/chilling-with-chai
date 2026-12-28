"""The topbar cup logo stays a 30x30 rounded square on narrow phones."""

import re
import unittest

from tests.frontend import PUBLIC


class TestFrontpageLogoCss(unittest.TestCase):
    def setUp(self):
        self.styles_css = (PUBLIC / "styles.css").read_text(encoding="utf-8")

    def _rule_body(self, selector_pattern):
        match = re.search(rf"{selector_pattern}\s*\{{([^}}]*)\}}", self.styles_css, re.S)
        self.assertIsNotNone(match, f"Missing CSS rule matching {selector_pattern}")
        return match.group(1)

    def test_brand_mark_stays_30x30_and_does_not_shrink(self):
        body = self._rule_body(r"(?:^|\n)\.brand-mark")
        self.assertRegex(body, r"\bwidth:\s*30px\s*;")
        self.assertRegex(body, r"\bheight:\s*30px\s*;")
        self.assertRegex(body, r"\bflex-shrink:\s*0\s*;")

    def test_dark_mode_brand_mark_keeps_border_inside_30x30_box(self):
        universal = self._rule_body(r"(?:^|\n)\*")
        self.assertRegex(universal, r"\bbox-sizing:\s*border-box\s*;")
        dark_mark = self._rule_body(r'html\[data-theme="dark"\]\s+\.brand-mark')
        self.assertRegex(dark_mark, r"\bborder:\s*1px\s+solid\b")
        self.assertNotRegex(dark_mark, r"\bwidth\s*:|\bheight\s*:|\bflex-shrink\s*:")

    def test_topbar_still_wraps_right_controls_and_preserves_room_header(self):
        topbar_sides = self._rule_body(r"\.topbar-left,\s*\.topbar-right")
        self.assertRegex(topbar_sides, r"\bflex-wrap:\s*wrap\s*;")
        room_brand_mini = self._rule_body(r"\.topbar--room\s+\.brand-mini")
        self.assertRegex(room_brand_mini, r"\bdisplay:\s*none\s*;")


if __name__ == "__main__":
    unittest.main()
