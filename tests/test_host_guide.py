import re
import unittest

from server.store import store
from tests.frontend import JS as APP


class TestHostGuide(unittest.TestCase):
    def test_every_published_game_tells_the_host_what_they_can_do(self):
        catalog = APP[APP.index("const GAME_RULES_CATALOG"):APP.index("function findGameRules")]
        entries = catalog.split("\n    key: ")[1:]
        for game in store.list_public_games():
            entry = next((e for e in entries if f'"{game["id"]}"' in e or f'tpl === "{game["template"]}"' in e), "")
            self.assertRegex(entry, r'host: \[\s+"', game["id"])

    def test_great_minds_host_learns_how_points_are_decided(self):
        entry = APP[APP.index('key: "great-minds"'):APP.index('key: "quick-bluff"')]
        self.assertRegex(entry, re.compile(r"host: \[.*tap two cards to merge.*Award Points", re.S))


if __name__ == "__main__":
    unittest.main()
