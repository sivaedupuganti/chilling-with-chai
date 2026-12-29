import re
import unittest

from scripts.validate_gameplay import PUBLISHED_EXPECTED_GAMES
from tests.frontend import INDEX_HTML, PUBLIC


class TestArcadeHub(unittest.TestCase):
    def test_hero_leads_with_host_and_keeps_join_and_feedback_accessible(self):
        hub_js = (PUBLIC / "hub.js").read_text(encoding="utf-8")
        intro, rest = hub_js.split('<div class="arcade-hero">', 1)[1].split('<form id="join-form"', 1)
        join_form, game_cards = rest.split("</form>", 1)

        self.assertIn("Free party games on one shared screen", intro)
        self.assertIn("Everyone plays on their phone, with no app or sign-up", intro)
        self.assertIn('id="btn-hero-host"', intro)
        self.assertEqual(intro.count("<button "), 1)
        self.assertIn("btn-lg", intro)
        self.assertNotIn("bug reports", intro)

        self.assertIn('id="join-name"', join_form)
        self.assertIn('id="join-code"', join_form)
        self.assertIn('id="btn-join-submit"', join_form)
        self.assertIn('id="btn-nav-feedback"', INDEX_HTML)
        self.assertIn('id="card-feedback-hub"', game_cards)

    def test_every_published_card_has_short_copy_and_a_duration(self):
        hub_js = (PUBLIC / "hub.js").read_text(encoding="utf-8")
        metadata = hub_js.split("const HUB_GAME_CARD_DETAILS = {", 1)[1].split("};", 1)[0]
        cards = {
            game_id: (description, int(minutes))
            for game_id, description, minutes in re.findall(
                r'"([a-z-]+)": \{ description: "([^"]+)", minutes: (\d+) \}', metadata
            )
        }
        for game_id in PUBLISHED_EXPECTED_GAMES:
            with self.subTest(game_id=game_id):
                description, minutes = cards[game_id]
                self.assertLess(len(description), 55)
                self.assertGreater(minutes, 0)

        self.assertEqual(cards["mind-dial"][1], 10)
        game_card = hub_js.split('<article class="game-card"', 1)[1].split("</article>", 1)[0]
        self.assertNotIn("game-rank-pill", game_card)
        self.assertNotIn("template-badge", game_card)

        game_metadata = hub_js.split('<div class="game-meta-row">', 1)[1].split("</div>", 1)[0]
        self.assertIn('about ${card.minutes} min', game_metadata)
        self.assertNotIn("timerSeconds", game_metadata)
        self.assertNotIn("version", game_metadata)
