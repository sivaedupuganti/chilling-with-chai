import re
import unittest

from server.game_logic import (
    Phases,
    build_room_deck,
    create_room,
    serialize_room_for_client,
    set_melody_language,
)
from server.melody_bank import MELODY_QUESTIONS


def _words(text):
    return " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "


class TestMelodyBank(unittest.TestCase):
    def test_no_question_names_its_own_answer(self):
        for q in MELODY_QUESTIONS:
            with self.subTest(question=q["id"]):
                answer = q["options"][q["answerIndex"]]
                self.assertNotIn(_words(answer), _words(q["text"]))

    def test_host_language_filter_uses_only_available_movies(self):
        config = {
            "id": "melody-movie-maestro",
            "template": "trivia",
            "content": {"questions": MELODY_QUESTIONS},
        }
        room = create_room("TEST", "host", config)
        self.assertEqual(len(room["deck"]), len(MELODY_QUESTIONS))
        host = serialize_room_for_client(room, "host")
        self.assertEqual(host["melodyLanguages"], ["English", "Hindi", "Telugu"])
        self.assertEqual(serialize_room_for_client(room, "guest")["melodyLanguages"], [])

        for language in host["melodyLanguages"]:
            with self.subTest(language=language):
                set_melody_language(room, language)
                expected = {card["id"] for card in MELODY_QUESTIONS if card.get("movieLanguage") == language}
                self.assertEqual({card["id"] for card in room["deck"]}, expected)
                self.assertEqual({card["id"] for card in build_room_deck(room)}, expected)

        set_melody_language(room, "Unavailable")
        self.assertEqual(room["settings"]["melodyLanguage"], "Telugu")
        room["phase"] = Phases.WRITING
        set_melody_language(room, "Hindi")
        self.assertEqual(room["settings"]["melodyLanguage"], "Telugu")
        room["phase"] = Phases.LOBBY
        set_melody_language(room, "")
        self.assertEqual(len(room["deck"]), len(MELODY_QUESTIONS))


if __name__ == "__main__":
    unittest.main()
