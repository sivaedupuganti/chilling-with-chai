"""Next Artist stays in view on the host screen (#370)."""

import unittest
from pathlib import Path

CSS = (Path(__file__).parent.parent / "public" / "hidden-artist.css").read_text(encoding="utf-8")


class NextArtistTests(unittest.TestCase):
    def test_the_host_bar_is_pinned_at_every_width(self):
        before_media = CSS.split("@media", 1)[0]
        self.assertRegex(before_media, r"\.ha-reveal-actions \{[^}]*position: fixed;")
        self.assertRegex(before_media, r"\.ha-reveal-host \{[^}]*padding-bottom:")


if __name__ == "__main__":
    unittest.main()
