import re
import unittest

from tests.frontend import CSS, JS


class TestDarkModeColors(unittest.TestCase):
    def setUp(self):
        self.app = JS
        self.css = CSS

    def test_inline_styles_do_not_fix_a_light_background_with_text(self):
        """A fixed light background keeps its glare in dark mode, or gets the theme's pale text on it."""
        for style in re.findall(r'style="([^"]*)"', self.app):
            if "bubble-canvas" in style or "min(76dvh" in style:
                continue  # sits behind the game canvas
            self.assertNotRegex(style, r"background:\s*#(?:f|e|d)", style)

    def test_every_tint_has_light_and_dark_values(self):
        used = set(re.findall(r"\btint-(?!card|pill|bg|border|ink|strong|solid)[a-z]+", self.app))
        self.assertGreaterEqual(used, {"tint-red", "tint-blue", "tint-green", "tint-amber", "tint-indigo", "tint-violet"})
        for tint in used:
            self.assertIn(f"\n.{tint} {{", self.css)
            self.assertIn(f'html[data-theme="dark"] .{tint} {{', self.css)


if __name__ == "__main__":
    unittest.main()
