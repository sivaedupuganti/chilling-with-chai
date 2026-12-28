import re
import unittest

from server.melody_bank import MELODY_QUESTIONS


def _words(text):
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "


class TestMelodyBank(unittest.TestCase):
    def test_no_question_names_its_own_answer(self):
        for q in MELODY_QUESTIONS:
            with self.subTest(question=q["id"]):
                answer = q["options"][q["answerIndex"]]
                self.assertNotIn(_words(answer), _words(q["text"]))


if __name__ == "__main__":
    unittest.main()
