"""The stylesheet only keeps rules for screens that still exist."""

import re
import unittest

from tests.frontend import CSS, PUBLIC, STYLESHEETS


class TestStyles(unittest.TestCase):
    def test_creator_studio_rules_are_gone(self):
        self.assertEqual(re.findall(r"\.(?:studio|cs|proposal)-[\w-]+", CSS), [])

    def test_every_stylesheet_is_loaded_and_closes_its_braces(self):
        on_other_pages = {"daily.css"}
        self.assertEqual(sorted(STYLESHEETS), sorted(p.name for p in PUBLIC.glob("*.css") if p.name not in on_other_pages))
        for name in [*STYLESHEETS, *on_other_pages]:
            css = (PUBLIC / name).read_text(encoding="utf-8")
            self.assertEqual(css.count("{"), css.count("}"), name)


if __name__ == "__main__":
    unittest.main()
