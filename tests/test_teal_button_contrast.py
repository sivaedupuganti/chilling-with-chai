import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "public" / "styles.css").read_text(encoding="utf-8")


def contrast_with_white(hex_color, brightness=1.0):
    channels = [min(255, int(hex_color[i : i + 2], 16) * brightness) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    # The filter shades the white text too, not only the button behind it.
    text = min(1.0, brightness)
    text = text / 12.92 if text <= 0.04045 else ((text + 0.055) / 1.055) ** 2.4
    return (text + 0.05) / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


def rule(selector):
    return re.search(r"^" + re.escape(selector) + r" \{(.*?)^\}", CSS, re.M | re.S).group(1)


class TealButtonContrastTests(unittest.TestCase):
    def check(self, color, hover_selector):
        brightness = float(re.search(r"brightness\(([\d.]+)\)", rule(hover_selector)).group(1))
        self.assertGreaterEqual(contrast_with_white(color), 4.5)
        self.assertGreaterEqual(contrast_with_white(color, brightness), 4.5)

    def test_light_theme(self):
        self.assertIn("background: var(--teal-deep);", rule(".btn-teal"))
        deep = re.search(r"--teal-deep: (#[0-9a-f]{6});", rule(":root")).group(1)
        self.check(deep, ".btn-teal:hover:not(:disabled)")

    def test_dark_theme(self):
        color = re.search(r"background: (#[0-9a-f]{6});", rule('html[data-theme="dark"] .btn-teal')).group(1)
        self.check(color, 'html[data-theme="dark"] .btn-teal:hover:not(:disabled)')


if __name__ == "__main__":
    unittest.main()
