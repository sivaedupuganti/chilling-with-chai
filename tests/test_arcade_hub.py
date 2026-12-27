import unittest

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
