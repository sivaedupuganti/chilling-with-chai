"""The clue box comes right after the secret word, above the speaking order (#253)."""

import os
import unittest

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public", "imposter.js")


class ImposterClueBoxTests(unittest.TestCase):
    def test_clue_box_is_between_the_secret_card_and_the_speaking_order(self):
        with open(PATH, encoding="utf-8") as fh:
            source = fh.read()
        secret = source.index("imp-private-card")
        box = source.index('id="imp-clue-form"')
        order = source.index("imp-order-card")
        self.assertLess(secret, box)
        self.assertLess(box, order)


if __name__ == "__main__":
    unittest.main()
