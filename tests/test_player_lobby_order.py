"""A player who has joined sees their next step first and the invite last (#254)."""

import os
import unittest

PUBLIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")


def player_lobby(filename, marker, end):
    with open(os.path.join(PUBLIC, filename), encoding="utf-8") as fh:
        source = fh.read()
    start = source.index(marker)
    return source[start:source.index(end, start)]


class PlayerLobbyOrderTests(unittest.TestCase):
    def test_code_rush_lists_teams_before_the_invite(self):
        lobby = player_lobby("codenames.js", '<section class="cn-lobby cn-lobby--player">', "</section>")
        self.assertLess(lobby.index("${teams}"), lobby.index("cn-join-card"))

    def test_imposter_word_shows_no_settings_and_the_invite_last(self):
        lobby = player_lobby("imposter.js", '<section class="imp-lobby">', "</section>")
        self.assertNotIn("settingsMarkup", lobby)
        self.assertLess(lobby.index("imp-wait-note"), lobby.index("imp-roster-card"))
        self.assertLess(lobby.index("imp-roster-card"), lobby.index("imp-join-card"))


if __name__ == "__main__":
    unittest.main()
