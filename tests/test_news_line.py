import datetime as dt
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NEWS = (ROOT / "public" / "news.js").read_text(encoding="utf-8")


def field(name):
    return re.search(rf'{name}: "([^"]*)"', NEWS).group(1)


class NewsLineTest(unittest.TestCase):
    def test_news_is_complete_and_short_enough_for_one_line(self):
        dt.date.fromisoformat(field("date"))
        self.assertTrue(field("text"))
        # "New this week: " plus this fits one line on a 390px phone.
        self.assertLessEqual(len(field("text")), 30)

    def test_link_stays_on_this_site(self):
        self.assertRegex(field("href"), r"^/[a-z0-9/-]*$")

    def test_loaded_before_the_hub_and_hidden_after_two_weeks(self):
        page = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        self.assertLess(page.index("/news.js"), page.index("/hub.js"))
        hub = (ROOT / "public" / "hub.js").read_text(encoding="utf-8")
        self.assertIn("const NEWS_DAYS = 14;", hub)
        self.assertIn("${renderNewsLine()}", hub)


if __name__ == "__main__":
    unittest.main()
