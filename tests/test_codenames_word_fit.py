import re
import unittest

from tests.frontend import CSS, JS


class TestCodenamesWordsStayOnOneLine(unittest.TestCase):
    """Issue #83: long words were cut in the middle on phones."""

    def setUp(self):
        self.app_js = JS
        self.phone_rule = re.search(r"\n  \.cn-word-en,\n  \.cn-word-te \{(.*?)\}", CSS, re.S).group(1)

    def test_both_lines_of_a_card_say_how_wide_they_are(self):
        self.assertIn('class="cn-word-en" style="--cn-ems:${codenamesWordEms(card.word)}"', self.app_js)
        self.assertIn('class="cn-word-te" style="--cn-ems:${codenamesWordEms(card.telugu)}"', self.app_js)

    def test_phones_size_the_word_to_the_card_and_never_cut_it(self):
        self.assertIn("word-break: normal", self.phone_rule)
        self.assertIn("/ var(--cn-ems", self.phone_rule)
        self.assertIn("scaleX(", self.phone_rule)


if __name__ == "__main__":
    unittest.main()
