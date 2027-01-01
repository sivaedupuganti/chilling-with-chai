"""Hidden Artist: privacy, live drawing, almost hints, rotation, scoring, persistence, and word bank."""

import copy
import json
import re
import shutil
import subprocess
import unittest

from server import app as app_mod, hidden_artist, store as store_mod
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    all_active_players_locked,
    create_room,
    enter_reveal,
    finalize_round_scores,
    remove_player,
    reset_game,
    serialize_room_for_client,
    skip_prompt,
    start_round,
    submit_answer,
    switch_room_game,
    unlock_answer,
)
from server.hidden_artist_bank import HIDDEN_ARTIST_PACKS, HIDDEN_ARTIST_WORDS
from server.room_persistence import RoomSnapshotStore
from server.security import check_kids_friendly
from server.theme_packs import theme_packs_for_game
from tests.frontend import CSS, JS, PUBLIC

GAMES = {g["id"]: g["live"] for g in store_mod._default_games()}


def new_room(players=4, rounds=0, turns=1, difficulty="all", timer=60):
    room = create_room("DRAW", "tv", game_config=copy.deepcopy(GAMES["hidden-artist"]))
    room["settings"]["roundCount"] = rounds
    room["settings"]["turnsPerPlayer"] = turns
    room["settings"]["difficulty"] = difficulty
    room["settings"]["timerSeconds"] = timer
    for i in range(players):
        add_or_reconnect_player(room, f"p{i}", f"Player {i:02d}")
    start_round(room)
    return room


def _string_values(obj):
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        out = []
        for v in obj.values():
            out.extend(_string_values(v))
        return out
    if isinstance(obj, list):
        out = []
        for item in obj:
            out.extend(_string_values(item))
        return out
    return []


# (a guess that is itself a card, the card it also scores for): the same drawing, so each is allowed on purpose.
CARD_NAMES_ALLOWED = {
    ("airplane", "paper airplane"), ("balloon", "party balloon"), ("bat", "cricket bat"), ("bed", "crib"),
    ("bed", "murphy bed"), ("boat", "paper boat"), ("boat", "ship"), ("bonfire", "campfire"),
    ("bow", "gift bow"), ("bus", "school bus"), ("cake", "birthday cake"), ("campfire", "bonfire"),
    ("cap", "hat"), ("cave", "underground cave"), ("clock", "cuckoo clock"), ("clock", "grandfather clock"),
    ("coconut tree", "palm tree"), ("crib", "bed"), ("cup", "chai cup"), ("drum", "festival drum"),
    ("feather", "peacock feather"), ("fire", "bonfire"), ("fire", "campfire"), ("hat", "snowman hat"),
    ("heart", "pixel heart"), ("lighthouse", "lighthouse beam"), ("lunchbox", "tiffin box"), ("magnet", "magnetism"),
    ("map", "treasure map"), ("mug", "cup"), ("palm tree", "coconut tree"), ("popcorn", "popcorn bucket"),
    ("rangoli", "chalk rangoli"), ("ship", "boat"), ("skateboard", "skateboarding"), ("sock", "stocking"),
    ("spotlight", "spotlight stage"), ("star", "gold star"), ("star", "sticker star"), ("tiffin box", "lunchbox"),
    ("train", "toy train"), ("trophy", "oscar trophy"), ("windmill", "wind turbine"),
}


class TestHiddenArtist(unittest.TestCase):
    def test_word_and_choices_stay_private_until_reveal(self):
        room = new_room(players=4)
        artist = room["hiddenArtist"]["artistId"]
        choices = list(room["hiddenArtist"]["wordChoices"])
        self.assertEqual(len(choices), 3)

        for viewer in ("p0", "p1", "p2", "p3", "tv"):
            view = serialize_room_for_client(room, viewer)
            self.assertIsNone(view["currentPrompt"])
            ha = view["hiddenArtist"]
            if viewer == artist:
                self.assertEqual(ha["wordChoices"], choices)
            else:
                self.assertEqual(ha["wordChoices"], [])
                self.assertEqual(ha["secretWord"], "")
                vals = _string_values(view)
                for ch in choices:
                    pat = re.compile(rf"\b{re.escape(ch['word'])}\b", re.IGNORECASE)
                    self.assertFalse(any(pat.search(s) for s in vals), ch["word"])

        secret = choices[0]["word"]
        self.assertFalse(hidden_artist.pick_word(room, "p1", 0))
        self.assertTrue(hidden_artist.pick_word(room, artist, 0))
        for viewer in ("p0", "p1", "p2", "p3", "tv"):
            view = serialize_room_for_client(room, viewer)
            ha = view["hiddenArtist"]
            if viewer == artist:
                self.assertEqual(ha["secretWord"], secret)
                self.assertEqual(ha["maskedWord"], "")
            else:
                self.assertEqual(ha["secretWord"], "")
                vals = _string_values(view)
                pat = re.compile(rf"\b{re.escape(secret)}\b", re.IGNORECASE)
                self.assertFalse(any(pat.search(s) for s in vals), secret)
                self.assertNotIn("_", "".join(c for c in ha["maskedWord"] if c.isalpha()))

        enter_reveal(room)
        tv_after = serialize_room_for_client(room, "tv")["hiddenArtist"]
        self.assertEqual(tv_after["result"]["word"], secret)

    def test_almost_hint_is_private_and_scoring_scales(self):
        room = new_room(players=3, timer=60)
        artist = room["hiddenArtist"]["artistId"]
        guessers = [p for p in room["players"] if p["id"] != artist]
        room["hiddenArtist"]["secretWord"] = "Elephant"
        room["hiddenArtist"]["wordChoices"] = []
        room["hiddenArtist"]["step"] = hidden_artist.STEP_DRAW
        room["roundEndsAt"] = hidden_artist._now_ms() + 45000

        room["settings"]["acceptCloseAnswers"] = False
        ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[0], "Elephnt")
        self.assertTrue(ok)
        self.assertEqual(outcome, "almost")
        self.assertFalse(is_pub)
        self.assertEqual(serialize_room_for_client(room, guessers[0]["id"])["hiddenArtist"]["myFeedback"]["status"], "almost")
        self.assertIsNone(serialize_room_for_client(room, guessers[1]["id"])["hiddenArtist"]["myFeedback"])
        self.assertEqual(serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"], [])

        # Exact match awards speed bonus, updates artist bonus, never leaks word in feed or answer
        ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[0], "the elephant!")
        self.assertTrue(ok)
        self.assertEqual(outcome, "correct")
        self.assertTrue(is_pub)
        self.assertGreaterEqual(guessers[0]["lastDelta"], 4)
        self.assertLessEqual(guessers[0]["lastDelta"], 10)
        self.assertNotIn("elephant", json.dumps(serialize_room_for_client(room, guessers[1]["id"])).lower())
        self.assertFalse(all_active_players_locked(room))
        self.assertFalse(unlock_answer(room, guessers[0]["id"]))

        ok, outcome, _ = hidden_artist.submit_guess(room, guessers[1], "elephant")
        self.assertTrue(ok)
        self.assertEqual(outcome, "correct")
        self.assertTrue(all_active_players_locked(room))
        artist_player = next(p for p in room["players"] if p["id"] == artist)
        self.assertEqual(artist_player["lastDelta"], 10)

    def test_close_answers_and_reveal_only_history(self):
        room = new_room(players=4)
        state = room["hiddenArtist"]
        artist = state["artistId"]
        first, second, third = [p for p in room["players"] if p["id"] != artist]
        hidden_artist.pick_word(room, artist, 0)
        state["secretWord"] = "Airplane"

        self.assertEqual(hidden_artist.submit_guess(room, first, "A bicycle")[1], "wrong")
        self.assertEqual(hidden_artist.submit_guess(room, first, "Aeroplane")[1], "correct")
        self.assertEqual(hidden_artist.submit_guess(room, second, "Airplnae")[1], "correct")
        self.assertEqual(hidden_artist.submit_guess(room, third, "Airplaze")[1], "almost")
        self.assertEqual(hidden_artist.submit_guess(room, third, "fuck")[1], "wrong")

        for viewer in ("tv", artist, first["id"], third["id"]):
            self.assertEqual(serialize_room_for_client(room, viewer)["hiddenArtist"]["guessHistory"], [])
        self.assertNotIn("Aeroplane", json.dumps(serialize_room_for_client(room, third["id"])))
        enter_reveal(room)
        history = serialize_room_for_client(room, "tv")["hiddenArtist"]["guessHistory"]
        self.assertEqual(
            {group["playerId"]: [(g["text"], g["status"]) for g in group["guesses"]] for group in history},
            {
                first["id"]: [("A bicycle", "missed"), ("Aeroplane", "correct")],
                second["id"]: [("Airplnae", "correct")],
                third["id"]: [("Airplaze", "missed")],
            },
        )

    def test_close_answer_edit_does_not_score_another_word(self):
        for word, guess in (
            ("Coral", "coal"),
            ("Sword", "word"),
            ("Glove", "love"),
            ("Monkey", "money"),
            ("Coral Reef", "coal reef"),
        ):
            with self.subTest(word=word, guess=guess):
                room = new_room(players=3)
                state = room["hiddenArtist"]
                artist = state["artistId"]
                guesser = next(p for p in room["players"] if p["id"] != artist)
                hidden_artist.pick_word(room, artist, 0)
                state["secretWord"] = word

                self.assertNotEqual(hidden_artist.submit_guess(room, guesser, guess)[1], "correct")
                self.assertEqual(guesser["score"], 0)
                self.assertEqual(state["solvedIds"], [])

    def test_close_answer_accepts_typos_and_simple_plurals(self):
        for guess, word in (
            ("airplnae", "Airplane"),
            ("airplan", "Airplane"),
            ("airplaane", "Airplane"),
            ("airplanes", "Airplane"),
            ("ice crem", "Ice Cream"),
        ):
            with self.subTest(guess=guess, word=word):
                self.assertTrue(hidden_artist._matches_close_answer(guess, word))

    def test_only_host_can_count_current_round_guess_once(self):
        host, artist, guesser, other = ("ha-count-host-identity", "ha-count-artist-identity",
                                        "ha-count-guesser-identity", "ha-count-other-identity")

        def act(kind, caller=host, **extra):
            return app_mod.handle_action({"type": kind, "code": code, "clientId": caller, **extra})

        status, created = app_mod.handle_action({
            "type": "create_room", "gameId": "hidden-artist", "clientId": host, "testRoom": True,
        })
        self.assertEqual(status, 200)
        code = created["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        for player in (artist, guesser, other, "ha-count-fourth-identity"):
            self.assertEqual(act("join_room", player, name=player[:18])[0], 200)
        self.assertEqual(act("update_settings", acceptCloseAnswers=False)[0], 200)
        self.assertEqual(act("start_game")[0], 200)
        self.assertEqual(act("ha_pick_word", artist, index=0)[0], 200)
        state = app_mod.rooms[code]["hiddenArtist"]
        state["secretWord"] = "Sofa"
        self.assertNotEqual(act("submit_answer", guesser, answer="Couch")[1]["outcome"], "correct")
        self.assertEqual(act("ha_count_guess", playerId=guesser, guessSeq=1, round=1)[0], 200)
        self.assertEqual(state["solvedIds"], [])
        self.assertEqual(act("leave_room", guesser)[0], 200)
        self.assertEqual(act("join_room", guesser, name="Returning player")[0], 200)
        status, reply = act("submit_answer", guesser, answer="Settee")
        self.assertEqual(status, 200, reply)
        self.assertIn(reply.get("outcome"), ("almost", "wrong"), reply)
        self.assertEqual(act("reveal_now")[0], 200)
        history = act("rejoin")[1]["room"]["hiddenArtist"]["guessHistory"]
        public_id = history[0]["playerId"]
        self.assertNotEqual(public_id, guesser)

        self.assertEqual([guess["seq"] for guess in history[0]["guesses"]], [1, 2])
        guess = {"playerId": public_id, "guessSeq": 2, "round": 1}
        self.assertEqual(act("ha_count_guess", other, **guess)[0], 403)
        self.assertEqual(act("ha_count_guess", **{**guess, "round": 2})[0], 200)
        self.assertEqual(state["solvedIds"], [])
        for _ in range(2):
            self.assertEqual(act("ha_count_guess", **guess)[0], 200)
        reveal = act("rejoin", other)[1]["room"]
        self.assertEqual(
            [guess["status"] for guess in reveal["hiddenArtist"]["guessHistory"][0]["guesses"]],
            ["missed", "counted"],
        )
        self.assertEqual(reveal["hiddenArtist"]["result"]["artistPoints"], 3)
        self.assertEqual(reveal["hiddenArtist"]["result"]["solvedCount"], 1)
        self.assertEqual(next(p["score"] for p in reveal["players"] if p["id"] == public_id), 4)
        self.assertEqual(act("next_round")[0], 200)
        self.assertEqual(state["guessHistory"], {})

    def test_everyday_names_score_and_never_stand_for_two_cards(self):
        for guess, word in (("pram", "Stroller"), ("Bunny", "Rabbit"), ("a lorry", "Truck"), ("bulb", "Lightbulb"),
                            ("plane", "Airplane"), ("hamburger", "Burger"), ("mobile", "Phone"), ("cot", "Crib"),
                            ("hotdog", "Hot Dog"), ("yoyo", "Yo Yo"), ("tortoise", "Turtle"), ("blackboard", "Chalkboard"),
                            ("pumpkin", "Jack O Lantern"), ("mic", "Microphone Stand")):
            self.assertTrue(hidden_artist._matches_close_answer(guess, word), f"{guess} for {word}")
        for group in hidden_artist.ANSWER_EQUIVALENTS:
            self.assertLessEqual(len([w for w in group if w in hidden_artist._DRAWABLE_WORDS]), 1, group)
        names = [w for group in hidden_artist.ANSWER_EQUIVALENTS for w in group]
        self.assertEqual(len(names), len(set(names)))
        self.assertFalse(hidden_artist._matches_close_answer("dog", "Cat"))

    def test_other_real_words_are_not_spelling_slips(self):
        for card, guess in (("clay pot", "kinda"), ("bread", "breed"), ("blender", "blunder"),
                            ("bandage", "bondage"), ("battery", "buttery"), ("cheetah", "leopard"),
                            ("turkey dinner", "roast chicken"), ("spoon", "ladle"), ("river", "canal")):
            self.assertFalse(hidden_artist._matches_close_answer(guess, card), (card, guess))
        for card, guess in (("cat", "kittens"), ("crib", "beds"), ("elephant", "elephent")):
            self.assertTrue(hidden_artist._matches_close_answer(guess, card), (card, guess))

    def test_plurals_of_accepted_names_cover_the_word_forms(self):
        for name, plural in (("bike", "bikes"), ("couch", "couches"), ("pushchair", "pushchairs"),
                             ("bunny", "bunnies"), ("kitten", "kittens")):
            self.assertIn(plural, hidden_artist._plurals(name))
        self.assertNotIn("subway", hidden_artist._plurals("sub"))

    def test_meanings_score_but_related_things_do_not(self):
        for guess, word in (("bed", "Crib"), ("crib", "Bed"), ("kitten", "Cat"), ("kitty", "Cat"), ("lunch box", "Lunchbox"),
                            ("clapping", "Applauding"), ("speed breaker", "Speed Bump"), ("loudspeaker", "Megaphone"),
                            ("elephent", "Elephant"), ("hamburgr", "Burger")):
            self.assertTrue(hidden_artist._matches_close_answer(guess, word), f"{guess} for {word}")
        for guess, word in (("dog", "Cat"), ("cat", "Dog"), ("puppy", "Cat"), ("alligator", "Crocodile"),
                            ("tiger", "Lion"), ("chair", "Table")):
            self.assertFalse(hidden_artist._matches_close_answer(guess, word), f"{guess} for {word}")

    def test_one_card_name_scores_for_another_only_on_purpose(self):
        cards = {w.replace(" ", ""): w for w in hidden_artist._DRAWABLE_WORDS}
        crossed = set()
        for word in hidden_artist._DRAWABLE_WORDS:
            for name in hidden_artist._accepted_names(word):
                other = cards.get(name.replace(" ", ""))
                if other and other != word:
                    crossed.add((other, word))
        self.assertEqual(crossed, CARD_NAMES_ALLOWED)
        for word in hidden_artist.CARD_MEANINGS:
            self.assertIn(word, hidden_artist._DRAWABLE_WORDS)

    def test_classify_guess_multi_word_and_edges(self):
        self.assertEqual(hidden_artist.classify_guess("Ice Cream", "ice cream"), "correct")
        self.assertEqual(hidden_artist.classify_guess("cream", "Ice Cream"), "almost")
        self.assertEqual(hidden_artist.classify_guess("a pizza", "Pizza"), "correct")
        self.assertEqual(hidden_artist.classify_guess("piza", "Pizza"), "almost")
        self.assertEqual(hidden_artist.classify_guess("x", "Pizza"), "wrong")
        self.assertEqual(hidden_artist.classify_guess("submarine", "Cat"), "wrong")

    def test_strokes_undo_clear_caps_and_reconnect_replay(self):
        room = new_room(players=3)
        artist = room["hiddenArtist"]["artistId"]
        other = next(p["id"] for p in room["players"] if p["id"] != artist)
        hidden_artist.pick_word(room, artist, 0)

        self.assertIsNone(hidden_artist.add_stroke(room, other, "s1", "#111827", 5, [10, 10, 50, 50]))
        delta = hidden_artist.add_stroke(room, artist, "s1", "#notacolor", 99, [-5, 10, 9999, 700])
        self.assertIsNotNone(delta)
        self.assertEqual(delta["stroke"]["color"], hidden_artist.BRUSH_COLORS[0])
        self.assertEqual(delta["stroke"]["size"], 14)
        self.assertEqual(delta["stroke"]["pts"], [0, 10, 800, 600])

        # Continuing the same stroke appends points in place.
        delta2 = hidden_artist.add_stroke(room, artist, "s1", "#111827", 14, [100, 200, 150, 250])
        self.assertIsNotNone(delta2)
        self.assertEqual(len(room["hiddenArtist"]["strokes"]), 1)
        self.assertEqual(len(room["hiddenArtist"]["strokes"][0]["pts"]), 8)

        # Mid-round snapshot persistence & reconnect replay preserves strokes.
        saved = RoomSnapshotStore.deserialize_room(json.loads(json.dumps(RoomSnapshotStore.serialize_room(room))))
        self.assertEqual(saved["hiddenArtist"]["strokes"], room["hiddenArtist"]["strokes"])

        self.assertIsNone(hidden_artist.undo_stroke(room, other))
        self.assertIsNotNone(hidden_artist.undo_stroke(room, artist))
        self.assertEqual(room["hiddenArtist"]["strokes"], [])

        hidden_artist.add_stroke(room, artist, "s2", "#2563eb", 5, [1, 2, 3, 4])
        self.assertIsNone(hidden_artist.clear_drawing(room, other))
        self.assertIsNotNone(hidden_artist.clear_drawing(room, "tv"))
        self.assertEqual(room["hiddenArtist"]["strokes"], [])

        # Enforces stroke cap
        for i in range(hidden_artist.MAX_STROKES + 5):
            hidden_artist.add_stroke(room, artist, f"cap-{i}", "#111827", 5, [10, 10])
        self.assertEqual(len(room["hiddenArtist"]["strokes"]), hidden_artist.MAX_STROKES)

    def test_rotation_skip_leave_forty_players_and_finish(self):
        room = new_room(players=3, turns=2)
        self.assertEqual(hidden_artist.total_rounds(room), 6)
        artists = []
        for r in range(6):
            artist = room["hiddenArtist"]["artistId"]
            artists.append(artist)
            hidden_artist.pick_word(room, artist, 0)
            if r == 0:
                skip_prompt(room)
                self.assertEqual(room["hiddenArtist"]["step"], hidden_artist.STEP_PICK)
                hidden_artist.pick_word(room, artist, 1)
            for p in room["players"]:
                if p["id"] != artist:
                    submit_answer(room, p["id"], room["hiddenArtist"]["secretWord"])
            enter_reveal(room)
            if r < 5:
                self.assertEqual(room["phase"], Phases.SCORED)
                start_round(room)
            else:
                self.assertEqual(room["phase"], Phases.REVEAL)
        self.assertEqual(sorted(artists), ["p0", "p0", "p1", "p1", "p2", "p2"])
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertTrue(len(room["winners"]) >= 1)

        # Artist leaving during pick reassigns; leaving during draw finishes round.
        room2 = new_room(players=4)
        a0 = room2["hiddenArtist"]["artistId"]
        remove_player(room2, a0)
        self.assertNotEqual(room2["hiddenArtist"]["artistId"], a0)
        a1 = room2["hiddenArtist"]["artistId"]
        hidden_artist.pick_word(room2, a1, 0)
        remove_player(room2, a1)
        self.assertEqual(room2["phase"], Phases.SCORED)

        # 40-player room scales artist bonus fairly (capped at 10).
        big = new_room(players=40)
        big_artist = big["hiddenArtist"]["artistId"]
        hidden_artist.pick_word(big, big_artist, 0)
        word = big["hiddenArtist"]["secretWord"]
        for p in big["players"]:
            if p["id"] != big_artist:
                submit_answer(big, p["id"], word)
        artist_obj = next(p for p in big["players"] if p["id"] == big_artist)
        self.assertEqual(artist_obj["lastDelta"], 10)

        reset_game(room)
        self.assertIsNone(room["hiddenArtist"])
        start_round(room)
        switch_room_game(room, copy.deepcopy(GAMES["quick-bluff"]))
        self.assertIsNone(serialize_room_for_client(room, "p0")["hiddenArtist"])

    def test_skip_word_rolls_back_mid_round_points(self):
        room = new_room(players=4, timer=60)
        artist = room["hiddenArtist"]["artistId"]
        guessers = [p for p in room["players"] if p["id"] != artist]
        hidden_artist.pick_word(room, artist, 0)
        secret = room["hiddenArtist"]["secretWord"]
        self.assertTrue(submit_answer(room, guessers[0]["id"], secret))
        self.assertGreater(guessers[0]["score"], 0)
        artist_player = next(p for p in room["players"] if p["id"] == artist)
        self.assertGreater(artist_player["score"], 0)

        self.assertTrue(skip_prompt(room))
        self.assertEqual(room["hiddenArtist"]["step"], hidden_artist.STEP_PICK)
        self.assertEqual(guessers[0]["score"], 0)
        self.assertEqual(artist_player["score"], 0)
        self.assertEqual(room["hiddenArtist"]["roundPoints"], {})

    def test_wrong_guess_containing_secret_word_stays_private(self):
        room = new_room(players=4, timer=60)
        artist = room["hiddenArtist"]["artistId"]
        guessers = [p for p in room["players"] if p["id"] != artist]
        room["hiddenArtist"]["secretWord"] = "Cat"
        room["hiddenArtist"]["wordChoices"] = []
        room["hiddenArtist"]["step"] = hidden_artist.STEP_DRAW

        for secret_leak in (
            "its a cat",
            "It's a cat!",
            "its a cats",
            "my_cat",
            "cat123",
            "itsacat",
            "catfish",
        ):
            ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[0], secret_leak)
            self.assertTrue(ok)
            self.assertIn(outcome, ("wrong", "almost"))
            self.assertFalse(is_pub, secret_leak)
            self.assertEqual(serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"], [])
            self.assertEqual(serialize_room_for_client(room, artist)["hiddenArtist"]["guessFeed"], [])
            self.assertNotIn("cat", json.dumps(serialize_room_for_client(room, guessers[1]["id"])).lower())

        # Short unrelated words must stay public when the secret word is short (3 letters).
        for safe_guess in ("dog", "its a hat", "red car"):
            ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[0], safe_guess)
            self.assertTrue(ok)
            self.assertEqual(outcome, "wrong")
            self.assertTrue(is_pub, safe_guess)
            self.assertEqual(serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"][-1]["text"], safe_guess)

        # Misspelled and inflected secret words inside sentences stay private.
        inflected_and_typo_cases = [
            ("Rocket", ("it is a rockt", "maybe a rokect", "two rockets")),
            ("Airplane", ("looks like airplanes", "it is an airplan", "tiny airplnae")),
            ("Party", ("looks like parties", "its a partey")),
            ("Dance", ("someone dancing", "they danced")),
            ("Knife", ("two knives", "a sharp knif")),
            ("Box", ("some boxes",)),
            ("Ice Cream", ("maybe ice-cream shop", "is that icecreamtruck", "it is ice creem", "its ice creams")),
            ("Hot Dog", ("looks like hot dogs", "is it hot dogz", "maybe hotdogz")),
        ]
        for secret, bad_guesses in inflected_and_typo_cases:
            room["hiddenArtist"]["secretWord"] = secret
            room["hiddenArtist"]["guessFeed"] = []
            for phrase in bad_guesses:
                ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[1], phrase)
                self.assertTrue(ok)
                self.assertIn(outcome, ("wrong", "almost"))
                self.assertFalse(is_pub, (secret, phrase))
                self.assertEqual(serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"], [], (secret, phrase))
                self.assertEqual(serialize_room_for_client(room, artist)["hiddenArtist"]["guessFeed"], [], (secret, phrase))
                self.assertEqual(
                    serialize_room_for_client(room, guessers[1]["id"])["hiddenArtist"]["myFeedback"]["guess"],
                    phrase,
                )

        # Common sentence filler words must not falsely hide unrelated guesses.
        for secret, safe_phrase in (("Bike", "looks like a car"), ("Tree", "its the car"), ("Cat", "its a bat")):
            room["hiddenArtist"]["secretWord"] = secret
            room["hiddenArtist"]["guessFeed"] = []
            ok, outcome, is_pub = hidden_artist.submit_guess(room, guessers[1], safe_phrase)
            self.assertTrue(ok)
            self.assertEqual(outcome, "wrong")
            self.assertTrue(is_pub, (secret, safe_phrase))
            self.assertEqual(serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"][0]["text"], safe_phrase)

    def test_misspelled_accepted_names_stay_off_the_public_feed(self):
        room = new_room(players=3, rounds=2)
        artist = room["hiddenArtist"]["artistId"]
        guesser = [p for p in room["players"] if p["id"] != artist][0]
        room["hiddenArtist"]["wordChoices"] = []
        room["hiddenArtist"]["step"] = hidden_artist.STEP_DRAW
        room["roundEndsAt"] = hidden_artist._now_ms() + 45000

        def feed(secret, guess):
            room["hiddenArtist"]["secretWord"] = secret
            room["hiddenArtist"]["guessFeed"] = []
            self.assertNotEqual(hidden_artist.submit_guess(room, guesser, guess)[1], "correct", (secret, guess))
            return serialize_room_for_client(room, "tv")["hiddenArtist"]["guessFeed"]

        for secret, guess in (("Bicycle", "byke"), ("Bicycle", "my bikee"), ("Bicycle", "mybike"),
                              ("Bicycle", "two bikes"), ("TV", "televizion"), ("Sofa", "kouch"),
                              ("Sofa", "red cuoch"), ("Airplane", "aeroplain"), ("Elevator", "lifft"),
                              ("Stroller", "pushchear"), ("Present", "giftbox")):
            self.assertEqual(feed(secret, guess), [], (secret, guess))
        for secret, guess in (("Submarine", "subway"), ("Bicycle", "red car")):
            self.assertEqual(feed(secret, guess)[-1]["text"], guess, (secret, guess))

    def test_play_again_offers_fresh_word_choices(self):
        room = new_room(players=4, rounds=2)
        first_choices = [c["word"] for c in room["hiddenArtist"]["wordChoices"]]
        self.assertEqual(len(first_choices), 3)

        # Play Again immediately after round 1 should not repeat the same 3 words in the same order.
        reset_game(room)
        start_round(room)
        second_choices = [c["word"] for c in room["hiddenArtist"]["wordChoices"]]
        self.assertEqual(len(second_choices), 3)
        self.assertNotEqual(second_choices, first_choices)
        self.assertEqual(set(first_choices).intersection(second_choices), set())

        # Difficulty-filtered Play Again also advances cleanly.
        easy_room = new_room(players=4, rounds=2, difficulty="easy")
        easy_first = [c["word"] for c in easy_room["hiddenArtist"]["wordChoices"]]
        reset_game(easy_room)
        start_round(easy_room)
        easy_second = [c["word"] for c in easy_room["hiddenArtist"]["wordChoices"]]
        self.assertEqual(set(easy_first).intersection(easy_second), set())

        # Even a tiny 3-word pool rotates order on Play Again instead of repeating identically.
        tiny_room = new_room(players=3, rounds=1)
        tiny_room["deck"] = [
            {"id": "t1", "word": "Sun", "difficulty": "easy"},
            {"id": "t2", "word": "Moon", "difficulty": "easy"},
            {"id": "t3", "word": "Star", "difficulty": "easy"},
        ]
        tiny_room["deckIndex"] = 0
        tiny_room["seenCards"] = {}
        start_round(tiny_room)
        tiny_first = [c["word"] for c in tiny_room["hiddenArtist"]["wordChoices"]]
        reset_game(tiny_room)
        start_round(tiny_room)
        tiny_second = [c["word"] for c in tiny_room["hiddenArtist"]["wordChoices"]]
        self.assertNotEqual(tiny_second, tiny_first)

    def test_large_or_invalid_size_points_and_index_handled_cleanly(self):
        room = new_room(players=3)
        artist = room["hiddenArtist"]["artistId"]
        hidden_artist.pick_word(room, artist, 0)

        for bad_size in (float("inf"), float("-inf"), float("nan"), 1e999, "inf", True, None, "abc", {}):
            delta = hidden_artist.add_stroke(room, artist, f"sz-{id(bad_size)}", "#111827", bad_size, [10, 10])
            self.assertIsNotNone(delta, repr(bad_size))
            self.assertEqual(delta["stroke"]["size"], hidden_artist.BRUSH_SIZES[0], repr(bad_size))
        # Huge finite positive integer clamps cleanly to thick brush.
        delta_huge = hidden_artist.add_stroke(room, artist, "sz-huge", "#111827", 10**500, [10, 10])
        self.assertEqual(delta_huge["stroke"]["size"], hidden_artist.BRUSH_SIZES[1])
        # Actually verify non-finite/huge coordinates don't crash.
        delta_pts = hidden_artist.add_stroke(
            room, artist, "pt-huge", "#111827", 5, [float("inf"), 10, 10**500, -10**500, 20, 30]
        )
        self.assertEqual(delta_pts["stroke"]["pts"], [800, 0, 20, 30])

        # Via handle_action, huge/invalid ha_pick_word index returns 400 (never unhandled error).
        st, created = app_mod.handle_action({"type": "create_room", "gameId": "hidden-artist", "clientId": "ha-h", "testRoom": True})
        self.assertEqual(st, 200)
        code = created["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        for pid in ("ha-p1", "ha-p2", "ha-p3"):
            app_mod.handle_action({"type": "join_room", "code": code, "clientId": pid, "name": pid})
        app_mod.handle_action({"type": "start_game", "code": code, "clientId": "ha-h"})
        live_artist = app_mod.rooms[code]["hiddenArtist"]["artistId"]

        for bad_idx in (float("inf"), float("nan"), 1e999, "1e999", 10**500, True, None, 1.5, -1, 3, "1" * 5000):
            status, body = app_mod.handle_action(
                {"type": "ha_pick_word", "code": code, "clientId": live_artist, "index": bad_idx}
            )
            self.assertEqual(status, 400, (repr(bad_idx), body))

    def test_stroke_limit_status_reported_by_server_and_cleared_on_undo(self):
        st, created = app_mod.handle_action({"type": "create_room", "gameId": "hidden-artist", "clientId": "hl-h", "testRoom": True})
        self.assertEqual(st, 200)
        code = created["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        for pid in ("hl-p1", "hl-p2", "hl-p3"):
            app_mod.handle_action({"type": "join_room", "code": code, "clientId": pid, "name": pid})
        app_mod.handle_action({"type": "start_game", "code": code, "clientId": "hl-h"})
        live_room = app_mod.rooms[code]
        live_artist = live_room["hiddenArtist"]["artistId"]
        app_mod.handle_action({"type": "ha_pick_word", "code": code, "clientId": live_artist, "index": 0})

        last_resp = None
        for i in range(hidden_artist.MAX_STROKES):
            status, last_resp = app_mod.handle_action({
                "type": "ha_stroke",
                "code": code,
                "clientId": live_artist,
                "strokeId": f"s-{i}",
                "color": "#111827",
                "size": 5,
                "pts": [10, 10],
            })
            self.assertEqual(status, 200)
            self.assertTrue(last_resp["ok"])
        self.assertTrue(last_resp["limitReached"])
        self.assertEqual(last_resp["limitReason"], "strokes")
        self.assertIn("limit", last_resp["message"].lower())

        # Continuation points belonging to the 120th stroke are still accepted.
        status, cont_resp = app_mod.handle_action({
            "type": "ha_stroke",
            "code": code,
            "clientId": live_artist,
            "strokeId": f"s-{hidden_artist.MAX_STROKES - 1}",
            "color": "#111827",
            "size": 5,
            "pts": [30, 30, 40, 40],
        })
        self.assertEqual(status, 200)
        self.assertTrue(cont_resp["ok"])
        self.assertEqual(len(live_room["hiddenArtist"]["strokes"]), hidden_artist.MAX_STROKES)
        self.assertEqual(live_room["hiddenArtist"]["strokes"][-1]["pts"], [10, 10, 30, 30, 40, 40])
        self.assertTrue(cont_resp["limitReached"])
        self.assertEqual(cont_resp["limitReason"], "strokes")

        # Extra stroke is rejected with explicit limit info and message.
        status, blocked = app_mod.handle_action({
            "type": "ha_stroke",
            "code": code,
            "clientId": live_artist,
            "strokeId": "s-over",
            "color": "#111827",
            "size": 5,
            "pts": [20, 20],
        })
        self.assertEqual(status, 200)
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["limitReached"])
        self.assertEqual(blocked["limitReason"], "strokes")
        self.assertIn("Undo or Clear", blocked["message"])

        # Serialized client view exposes limit status.
        ha_view = serialize_room_for_client(live_room, live_artist)["hiddenArtist"]
        self.assertTrue(ha_view["limitReached"])
        self.assertEqual(ha_view["strokeCount"], hidden_artist.MAX_STROKES)
        self.assertEqual(ha_view["maxStrokes"], hidden_artist.MAX_STROKES)
        self.assertEqual(ha_view["maxPoints"], hidden_artist.MAX_POINTS_PER_ROUND)

        # Undo frees capacity immediately.
        status, undone = app_mod.handle_action({"type": "ha_undo", "code": code, "clientId": live_artist})
        self.assertEqual(status, 200)
        self.assertFalse(undone["limitReached"])
        self.assertEqual(undone["strokeCount"], hidden_artist.MAX_STROKES - 1)

    def test_mind_dial_leaderboard_scale_unchanged(self):
        room_js = (PUBLIC / "room.js").read_text(encoding="utf-8")
        self.assertIn('room.template === "mind-dial" ? Math.max(8, topScore)', room_js)
        self.assertIn('room.template === "hidden-artist" ? Math.max(10, topScore)', room_js)

    def test_mobile_touch_action_canvas_fit_and_feed_contrast(self):
        self.assertIn("touch-action: none;", CSS)
        self.assertIn("handleHiddenArtistDrawEvent", JS)
        self.assertTrue((PUBLIC / "hidden-artist.js").is_file())
        self.assertTrue((PUBLIC / "hidden-artist.css").is_file())
        ha_css = (PUBLIC / "hidden-artist.css").read_text(encoding="utf-8")
        ha_js = (PUBLIC / "hidden-artist.js").read_text(encoding="utf-8")
        self.assertIn("calc(44dvh * 4 / 3)", ha_css)
        self.assertIn("calc(62dvh * 4 / 3)", ha_css)
        self.assertIn("calc(68dvh * 4 / 3)", ha_css)
        self.assertNotIn('class="ha-feed-name" style="color:', ha_js)
        self.assertIn("color: var(--ink);", ha_css)
        self.assertIn('ha.step === "pick" ? (ha.wordChoices || []).map((c) => c.word).join("|") : ""', ha_js)
        self.assertIn('document.getElementById("ha-feed-count")', ha_js)
        self.assertEqual(ha_js.count('id="ha-feed-count"'), 3)

        if shutil.which("node"):
            harness = r"""
                const assert = require("node:assert/strict");
                const fs = require("node:fs");
                const vm = require("node:vm");
                const src = fs.readFileSync("public/hidden-artist.js", "utf8");

                const makeHarness = () => {
                  const elements = {};
                  const listeners = {};
                  const sent = [];
                  const toasts = [];
                  let resyncs = 0;
                  let resolvers = [];
                  let timerCb = null;
                  const canvas = {
                    getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }),
                    getContext: () => ({
                      save() {}, restore() {}, clearRect() {}, beginPath() {},
                      arc() {}, fill() {}, moveTo() {}, lineTo() {}, stroke() {},
                    }),
                    setPointerCapture() {},
                    addEventListener(type, fn) {
                      (listeners[type] = listeners[type] || []).push(fn);
                    },
                  };
                  const noticeEl = {
                    textContent: "",
                    classList: {
                      hidden: true,
                      add(c) { if (c === "hidden") this.hidden = true; },
                      remove(c) { if (c === "hidden") this.hidden = false; },
                    },
                  };
                  elements["ha-canvas"] = canvas;
                  elements["ha-limit-notice"] = noticeEl;
                  const sandbox = {
                    document: {
                      getElementById: (id) => elements[id] || null,
                      querySelectorAll: () => [],
                    },
                    window: {},
                    getMe: () => ({ id: "p0" }),
                    esc: (s) => String(s),
                    initials: () => "AB",
                    sendAction: (payload) => new Promise((resolve) => {
                      sent.push(payload);
                      resolvers.push(resolve);
                    }),
                    renderLeaderboard: () => "",
                    showToast: (msg, isErr) => toasts.push({ msg, isErr }),
                    resyncRoom: () => { resyncs += 1; },
                    setTimeout: (fn) => { timerCb = fn; return 1; },
                    clearTimeout: () => { timerCb = null; },
                    state: { room: { code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", players: [{ id: "p0", name: "A" }], hiddenArtist: { step: "draw", artistId: "p0", strokes: [], strokeSeq: 0, maxStrokes: 120, maxPoints: 3600 } } },
                  };
                  vm.runInNewContext(src, sandbox);
                  const fire = (type, evt) => {
                    for (const fn of listeners[type] || []) fn({ preventDefault() {}, ...evt });
                  };
                  const flushMicrotasks = () => new Promise((r) => setImmediate(r));
                  return { sandbox, canvas, noticeEl, sent, toasts, fire, resolvers, flushMicrotasks, getTimer: () => timerCb, clearTimer: () => { timerCb = null; }, getResyncs: () => resyncs, elements };
                };

                (async () => {
                  // 1. Coordinate letterbox mapping
                  const h0 = makeHarness();
                  const makeCanvas = (left, top, width, height) => ({
                    getBoundingClientRect: () => ({ left, top, width, height }),
                  });
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(10, 20, 400, 300), { clientX: 210, clientY: 170 })),
                    [400, 300]
                  );
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(0, 0, 600, 300), { clientX: 100, clientY: 0 })),
                    [0, 0]
                  );
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(0, 0, 600, 300), { clientX: 500, clientY: 300 })),
                    [800, 600]
                  );
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(0, 0, 600, 300), { clientX: 300, clientY: 150 })),
                    [400, 300]
                  );
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(0, 0, 400, 500), { clientX: 0, clientY: 100 })),
                    [0, 0]
                  );
                  assert.deepEqual(
                    Array.from(h0.sandbox.haPointerToCanvas(makeCanvas(0, 0, 400, 500), { clientX: 400, clientY: 400 })),
                    [800, 600]
                  );

                  // 2. Single in-flight request coalesces all waiting points into the next request
                  const h1 = makeHarness();
                  h1.sandbox.bindHiddenArtistCanvas(h1.canvas);
                  h1.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  h1.fire("pointermove", { pointerId: 1, clientX: 20, clientY: 20 });
                  const firstTimer = h1.getTimer();
                  assert.ok(firstTimer, "initial flush timer scheduled");
                  h1.clearTimer();
                  firstTimer();
                  await h1.flushMicrotasks();
                  assert.equal(h1.sent.length, 1);
                  assert.deepEqual(Array.from(h1.sent[0].pts), [10, 10, 20, 20]);

                  // While request #1 is still in flight, multiple moves arrive; zero extra requests queued.
                  h1.fire("pointermove", { pointerId: 1, clientX: 30, clientY: 30 });
                  h1.fire("pointermove", { pointerId: 1, clientX: 40, clientY: 40 });
                  h1.fire("pointermove", { pointerId: 1, clientX: 50, clientY: 50 });
                  assert.equal(h1.getTimer(), null, "must not queue another timer while request is in flight");
                  assert.equal(h1.sent.length, 1);

                  h1.resolvers.shift()({ ok: true, strokeSeq: 1, limitReached: false, maxStrokes: 120, maxPoints: 3600 });
                  await h1.flushMicrotasks();
                  await h1.flushMicrotasks();
                  assert.equal(h1.sent.length, 2);
                  assert.deepEqual(Array.from(h1.sent[1].pts), [30, 30, 40, 40, 50, 50]);

                  // 3. Multi-touch: secondary finger is ignored and cannot jump stroke or end it early
                  const h2 = makeHarness();
                  h2.sandbox.bindHiddenArtistCanvas(h2.canvas);
                  h2.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  h2.fire("pointerdown", { pointerId: 2, clientX: 700, clientY: 500 });
                  h2.fire("pointermove", { pointerId: 2, clientX: 750, clientY: 550 });
                  h2.fire("pointermove", { pointerId: 1, clientX: 40, clientY: 40 });
                  h2.fire("pointerup", { pointerId: 2, clientX: 750, clientY: 550 });
                  h2.fire("pointermove", { pointerId: 1, clientX: 80, clientY: 80 });
                  h2.fire("pointerup", { pointerId: 1, clientX: 80, clientY: 80 });
                  await h2.flushMicrotasks();
                  assert.equal(h2.sent.length, 1);
                  assert.deepEqual(Array.from(h2.sent[0].pts), [10, 10, 40, 40, 80, 80]);

                  // 4. Stroke limit stops local drawing, notifies artist, and resyncs on server rejection
                  const h3 = makeHarness();
                  h3.elements["ha-main"] = { innerHTML: "" };
                  h3.elements["ha-side"] = { innerHTML: "" };
                  h3.sandbox.mountHiddenArtist({ innerHTML: "" }, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: false,
                    players: [{ id: "p0", name: "A" }],
                    hiddenArtist: { step: "draw", artistId: "p0", strokes: [{ id: "s0", color: "#111827", size: 5, pts: [5, 5] }], strokeSeq: 1, maxStrokes: 1, maxPoints: 3600, limitReached: true, limitReason: "strokes" },
                  });
                  h3.sandbox.bindHiddenArtistCanvas(h3.canvas);
                  h3.fire("pointerdown", { pointerId: 1, clientX: 100, clientY: 100 });
                  assert.equal(h3.sent.length, 0, "must not send or draw local stroke once limit is reached");
                  assert.equal(h3.noticeEl.classList.hidden, false);
                  assert.equal(h3.toasts.length, 1);

                  // Server limit rejection triggers resync even if strokeSeq matches.
                  const h4 = makeHarness();
                  h4.elements["ha-main"] = { innerHTML: "" };
                  h4.elements["ha-side"] = { innerHTML: "" };
                  const root4 = { innerHTML: "" };
                  h4.sandbox.mountHiddenArtist(root4, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: false,
                    players: [{ id: "p0", name: "A" }],
                    hiddenArtist: { step: "draw", artistId: "p0", strokes: [], strokeSeq: 1, maxStrokes: 120, maxPoints: 3600, limitReached: false },
                  });
                  h4.sandbox.bindHiddenArtistCanvas(h4.canvas);
                  h4.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  h4.fire("pointerup", { pointerId: 1, clientX: 10, clientY: 10 });
                  await h4.flushMicrotasks();
                  assert.equal(h4.sent.length, 1);
                  h4.resolvers.shift()({ ok: false, limitReached: true, limitReason: "points", strokeCount: 0, maxStrokes: 120, pointCount: 0, maxPoints: 3600, message: "Drawing limit reached" });
                  await h4.flushMicrotasks();
                  await h4.flushMicrotasks();
                  assert.equal(h4.getResyncs(), 1);
                  assert.equal(h4.noticeEl.classList.hidden, false);
                  h4.sandbox.mountHiddenArtist(root4, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: false,
                    players: [{ id: "p0", name: "A" }],
                    hiddenArtist: { step: "draw", artistId: "p0", strokes: [], strokeSeq: 1, maxStrokes: 120, maxPoints: 3600, limitReached: true, limitReason: "points" },
                  });
                  assert.equal(vm.runInNewContext("haStrokes.length", h4.sandbox), 0);

                  // 5. The 120th stroke keeps uploading continuation chunks instead of cutting off after chunk 1
                  const h5 = makeHarness();
                  const preStrokes = Array.from({ length: 119 }, (_, idx) => ({ id: `pre-${idx}`, color: "#111827", size: 5, pts: [idx, idx] }));
                  h5.elements["ha-main"] = { innerHTML: "" };
                  h5.elements["ha-side"] = { innerHTML: "" };
                  h5.sandbox.mountHiddenArtist({ innerHTML: "" }, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: false,
                    players: [{ id: "p0", name: "A" }],
                    hiddenArtist: { step: "draw", artistId: "p0", strokes: preStrokes, strokeSeq: 119, maxStrokes: 120, maxPoints: 3600, limitReached: false },
                  });
                  h5.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  h5.fire("pointermove", { pointerId: 1, clientX: 20, clientY: 20 });
                  const t5 = h5.getTimer();
                  assert.ok(t5);
                  h5.clearTimer();
                  t5();
                  await h5.flushMicrotasks();
                  assert.equal(h5.sent.length, 1);
                  h5.fire("pointermove", { pointerId: 1, clientX: 30, clientY: 30 });
                  h5.fire("pointermove", { pointerId: 1, clientX: 40, clientY: 40 });
                  h5.resolvers.shift()({ ok: true, strokeSeq: 120, strokeCount: 120, maxStrokes: 120, pointCount: 121, maxPoints: 3600, limitReached: true, limitReason: "strokes", message: "Stroke limit reached" });
                  await h5.flushMicrotasks();
                  await h5.flushMicrotasks();
                  assert.equal(h5.getResyncs(), 0, "must not resync while continuing 120th stroke");
                  assert.equal(h5.sent.length, 2, "continuation chunk of 120th stroke must still be sent");
                  assert.equal(h5.sent[1].strokeId, h5.sent[0].strokeId);
                  assert.deepEqual(Array.from(h5.sent[1].pts), [30, 30, 40, 40]);
                  h5.resolvers.shift()({ ok: true, strokeSeq: 121, strokeCount: 120, maxStrokes: 120, pointCount: 123, maxPoints: 3600, limitReached: true, limitReason: "strokes", message: "Stroke limit reached" });
                  h5.fire("pointerup", { pointerId: 1, clientX: 40, clientY: 40 });
                  await h5.flushMicrotasks();
                  // Starting a 121st stroke is blocked cleanly.
                  h5.fire("pointerdown", { pointerId: 1, clientX: 100, clientY: 100 });
                  assert.equal(h5.sent.length, 2);

                  // 6. Network/5xx errors requeue the lost chunk ahead of newer points; 4xx does not retry forever
                  const makeFetchHarness = (responder) => {
                    const h = makeHarness();
                    const fetchCalls = [];
                    h.sandbox.apiFetch = (url, opts) => {
                      const body = JSON.parse(opts.body);
                      fetchCalls.push(body);
                      return responder(body, fetchCalls.length);
                    };
                    return { ...h, fetchCalls };
                  };
                  let failFirst = true;
                  const h6 = makeFetchHarness((_body, n) => {
                    if (n === 1 && failFirst) {
                      failFirst = false;
                      return Promise.reject(new Error("offline"));
                    }
                    return Promise.resolve({ ok: true, status: 200, data: { ok: true, strokeSeq: n, limitReached: false, maxStrokes: 120, maxPoints: 3600 } });
                  });
                  h6.sandbox.bindHiddenArtistCanvas(h6.canvas);
                  h6.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  h6.fire("pointermove", { pointerId: 1, clientX: 20, clientY: 20 });
                  const t6a = h6.getTimer();
                  h6.clearTimer();
                  t6a();
                  await h6.flushMicrotasks();
                  // Move while request #1 fails; retry must prepend [10,10,20,20] ahead of [30,30].
                  h6.fire("pointermove", { pointerId: 1, clientX: 30, clientY: 30 });
                  await h6.flushMicrotasks();
                  const t6b = h6.getTimer();
                  assert.ok(t6b, "retry flush must be scheduled after network error");
                  h6.clearTimer();
                  t6b();
                  await h6.flushMicrotasks();
                  await h6.flushMicrotasks();
                  assert.equal(h6.fetchCalls.length, 2);
                  assert.deepEqual(Array.from(h6.fetchCalls[1].pts), [10, 10, 20, 20, 30, 30]);

                  // Non-JSON (empty) 200 response on ha_stroke is retried too.
                  const h6nonJson = makeFetchHarness((_body, n) =>
                    n === 1
                      ? Promise.resolve({ ok: true, status: 200, data: {} })
                      : Promise.resolve({ ok: true, status: 200, data: { ok: true, strokeSeq: 1, limitReached: false } })
                  );
                  h6nonJson.sandbox.bindHiddenArtistCanvas(h6nonJson.canvas);
                  h6nonJson.fire("pointerdown", { pointerId: 1, clientX: 5, clientY: 5 });
                  h6nonJson.fire("pointerup", { pointerId: 1, clientX: 5, clientY: 5 });
                  await h6nonJson.flushMicrotasks();
                  assert.equal(h6nonJson.fetchCalls.length, 1);
                  const t6nj = h6nonJson.getTimer();
                  assert.ok(t6nj, "retry flush must be scheduled after non-JSON 200 response");
                  h6nonJson.clearTimer();
                  t6nj();
                  await h6nonJson.flushMicrotasks();
                  assert.equal(h6nonJson.fetchCalls.length, 2);

                  // 4xx rejection is NOT retried endlessly.
                  const h6err4 = makeFetchHarness(() => Promise.resolve({ ok: false, status: 400, data: { message: "Invalid" } }));
                  h6err4.sandbox.bindHiddenArtistCanvas(h6err4.canvas);
                  h6err4.fire("pointerdown", { pointerId: 1, clientX: 5, clientY: 5 });
                  h6err4.fire("pointerup", { pointerId: 1, clientX: 5, clientY: 5 });
                  await h6err4.flushMicrotasks();
                  assert.equal(h6err4.fetchCalls.length, 1);
                  assert.equal(h6err4.getTimer(), null, "must not retry deterministic 4xx rejection");

                  // 7. Rebuilding the canvas mid-stroke (or window blur) resets active pointer so drawing never gets stuck
                  const h7 = makeHarness();
                  const winListeners = {};
                  h7.sandbox.window = {
                    addEventListener(type, fn) {
                      (winListeners[type] = winListeners[type] || []).push(fn);
                    },
                  };
                  const makeCanvasEl = () => {
                    const ls = {};
                    return {
                      isConnected: true,
                      getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }),
                      getContext: () => ({
                        save() {}, restore() {}, clearRect() {}, beginPath() {},
                        arc() {}, fill() {}, moveTo() {}, lineTo() {}, stroke() {},
                      }),
                      setPointerCapture() {},
                      addEventListener(type, fn) { (ls[type] = ls[type] || []).push(fn); },
                      fire(type, evt) { for (const fn of ls[type] || []) fn({ preventDefault() {}, ...evt }); },
                    };
                  };
                  const c1 = makeCanvasEl();
                  const c2 = makeCanvasEl();
                  h7.elements["ha-main"] = { innerHTML: "" };
                  h7.elements["ha-side"] = { innerHTML: "" };
                  h7.elements["ha-canvas"] = c1;
                  const root7 = { innerHTML: "" };
                  h7.sandbox.mountHiddenArtist(root7, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: false,
                    players: [{ id: "p0", name: "Alice" }],
                    hiddenArtist: { step: "draw", artistId: "p0", artistName: "Alice", strokes: [], strokeSeq: 0, maxStrokes: 120, maxPoints: 3600 },
                  });
                  c1.fire("pointerdown", { pointerId: 1, clientX: 10, clientY: 10 });
                  // Simulate canvas DOM rebuild mid-stroke (no pointerup fired on c1).
                  c1.isConnected = false;
                  h7.elements["ha-canvas"] = c2;
                  h7.sandbox.mountHiddenArtist(root7, {
                    code: "DRAW", round: 1, phase: "writing", template: "hidden-artist", isHost: true,
                    players: [{ id: "p0", name: "Alice" }],
                    hiddenArtist: { step: "draw", artistId: "p0", artistName: "Alice", strokes: [], strokeSeq: 0, maxStrokes: 120, maxPoints: 3600 },
                  });
                  await h7.flushMicrotasks();
                  // Resolve stroke 1 upload so next stroke starts cleanly.
                  h7.resolvers.shift()({ ok: true, strokeSeq: 1, limitReached: false });
                  await h7.flushMicrotasks();
                  c2.fire("pointerdown", { pointerId: 1, clientX: 50, clientY: 50 });
                  c2.fire("pointermove", { pointerId: 1, clientX: 70, clientY: 70 });
                  // Simulate delayed pointerup on detached c1 — must not cancel active stroke on c2.
                  c1.fire("pointerup", { pointerId: 1, clientX: 10, clientY: 10 });
                  c2.fire("pointermove", { pointerId: 1, clientX: 90, clientY: 90 });
                  // Window blur cleanly ends active stroke on c2 and commits points.
                  for (const fn of winListeners["blur"] || []) fn();
                  await h7.flushMicrotasks();
                  assert.equal(h7.sent.length, 2, "new canvas must accept strokes after mid-stroke rebuild");
                  assert.deepEqual(Array.from(h7.sent[1].pts), [50, 50, 70, 70, 90, 90]);
                })().catch((err) => {
                  console.error(err);
                  process.exit(1);
                });
            """
            res = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)

    def test_small_phone_artist_toolbar_fits_above_fold(self):
        ha_css = (PUBLIC / "hidden-artist.css").read_text(encoding="utf-8")
        self.assertIn(".ha-stage:has(.ha-stage-draw) .stage-stack", ha_css)
        self.assertNotIn(".ha-stage .stage-stack", ha_css)
        self.assertIn("flex: none;", ha_css)
        self.assertIn(
            "@media (max-width: 360px), (max-width: 899px) and (max-height: 600px)",
            ha_css,
        )
        self.assertNotIn("@media (max-width: 360px), (max-height: 600px)", ha_css)
        self.assertIn("calc(30dvh * 4 / 3)", ha_css)
        self.assertIn("max-height: 30dvh;", ha_css)
        self.assertIn("grid-template-columns: repeat(6, minmax(44px, 1fr));", ha_css)
        self.assertIn("@media (max-width: 317px)", ha_css)
        self.assertIn("grid-template-columns: repeat(3, minmax(44px, 1fr));", ha_css)
        self.assertIn("min-width: 44px;", ha_css)
        self.assertIn("min-height: 44px;", ha_css)

    def test_desktop_guess_history_expands_without_clipping_and_wraps_long_guesses(self):
        ha_css = (PUBLIC / "hidden-artist.css").read_text(encoding="utf-8")
        desktop_block = ha_css.split("@media (min-width: 900px)", 1)[1].split("@media (min-width: 1200px)", 1)[0]
        hist_match = re.search(r"\.ha-guess-history\s*\{([^}]+)\}", desktop_block)
        self.assertIsNotNone(hist_match)
        hist_rules = hist_match.group(1)
        self.assertIn("max-height: none;", hist_rules)
        self.assertIn("overflow-y: visible;", hist_rules)
        self.assertNotIn("100dvh - 540px", hist_rules)

        item_match = re.search(r"\.ha-feed-item\s*\{([^}]+)\}", ha_css)
        self.assertIsNotNone(item_match)
        self.assertIn("min-width: 0;", item_match.group(1))
        self.assertIn("overflow-wrap: anywhere;", item_match.group(1))
        self.assertRegex(ha_css, r"\.ha-feed-item\s*>\s*span\s*\{[^}]*min-width:\s*0;")

        if shutil.which("node"):
            harness = r"""
                const assert = require("node:assert/strict");
                const fs = require("node:fs");
                const vm = require("node:vm");
                const src = fs.readFileSync("public/hidden-artist.js", "utf8");
                const sandbox = {
                  document: { getElementById: () => null, querySelectorAll: () => [] },
                  window: {},
                  getMe: () => ({ id: "host" }),
                  esc: (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
                  initials: () => "AB",
                  sendAction: () => Promise.resolve({ ok: true }),
                  renderLeaderboard: () => "",
                  showToast: () => {},
                  resyncRoom: () => {},
                  state: { room: {} },
                };
                vm.runInNewContext(src, sandbox);
                const long36 = "supercalifragilisticexpialidocious12";
                const room = {
                  code: "DRAW",
                  round: 1,
                  phase: "scored",
                  template: "hidden-artist",
                  isHost: true,
                  players: [
                    { id: "p0", name: "ArtistPlayerOne" },
                    { id: "p1", name: "GuesserPlayerOne" },
                    { id: "p2", name: "GuesserPlayerTwo" },
                    { id: "p3", name: "GuesserPlayerThree" },
                  ],
                  hiddenArtist: {
                    artistId: "p0",
                    artistName: "ArtistPlayerOne",
                    solvedIds: ["p3"],
                    result: { word: "Elephant", artistName: "ArtistPlayerOne", artistPoints: 4, solved: [{ name: "GuesserPlayerThree", points: 6 }] },
                    guessHistory: [
                      {
                        playerId: "p1",
                        name: "GuesserPlayerOne",
                        guesses: [
                          { seq: 1, text: long36, status: "missed" },
                          { seq: 2, text: long36, status: "missed" },
                          { seq: 3, text: long36, status: "missed" },
                          { seq: 4, text: long36, status: "missed" },
                        ],
                      },
                      {
                        playerId: "p2",
                        name: "GuesserPlayerTwo",
                        guesses: [
                          { seq: 1, text: long36, status: "missed" },
                          { seq: 2, text: long36, status: "missed" },
                          { seq: 3, text: long36, status: "missed" },
                        ],
                      },
                      {
                        playerId: "p3",
                        name: "GuesserPlayerThree",
                        guesses: [
                          { seq: 1, text: long36, status: "missed" },
                          { seq: 2, text: long36, status: "missed" },
                          { seq: 3, text: "Elephant", status: "correct" },
                        ],
                      },
                    ],
                  },
                };
                const html = sandbox.renderHiddenArtistRevealMain(room);
                assert.ok(html.includes('class="ha-feed ha-guess-history"'));
                assert.ok(html.includes("Show 1 earlier guess"));
                assert.equal((html.match(/Count it/g) || []).length, 7);
                assert.ok(html.includes("✓ Correct"));
            """
            res = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr or res.stdout)


class TestHiddenArtistBank(unittest.TestCase):
    ALL_WORDS = HIDDEN_ARTIST_WORDS + [w for pack in HIDDEN_ARTIST_PACKS.values() for w in pack]

    def test_at_least_500_words_split_and_themed(self):
        self.assertGreaterEqual(len(HIDDEN_ARTIST_WORDS), 500)
        easy = [w for w in HIDDEN_ARTIST_WORDS if w["difficulty"] == "easy"]
        hard = [w for w in HIDDEN_ARTIST_WORDS if w["difficulty"] == "hard"]
        self.assertGreaterEqual(len(easy), 200)
        self.assertGreaterEqual(len(hard), 200)
        self.assertEqual(
            [p["id"] for p in theme_packs_for_game("hidden-artist")],
            ["classic", "holiday", "kids", "desi", "pop", "sankranti"],
        )

    def test_unique_short_and_kid_safe(self):
        ids = [w["id"].lower() for w in self.ALL_WORDS]
        texts = [w["word"].lower() for w in self.ALL_WORDS]
        self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])
        self.assertEqual(sorted({t for t in texts if texts.count(t) > 1}), [])
        for entry in self.ALL_WORDS:
            self.assertTrue(check_kids_friendly(entry["word"])[0], entry["word"])
            self.assertLessEqual(len(entry["word"]), 24, entry["word"])

    def test_guess_reply_carries_no_room_that_could_overwrite_the_reveal(self):
        _st, created = app_mod.handle_action({"type": "create_room", "gameId": "hidden-artist", "clientId": "gr-h", "testRoom": True})
        code = created["room"]["code"]
        for pid in ("gr-a", "gr-b", "gr-c"):
            app_mod.handle_action({"type": "join_room", "code": code, "clientId": pid, "name": pid})
        app_mod.handle_action({"type": "start_game", "code": code, "clientId": "gr-h"})
        room = app_mod.rooms[code]
        self.addCleanup(app_mod.rooms.pop, code, None)
        artist = room["hiddenArtist"]["artistId"]
        app_mod.handle_action({"type": "ha_pick_word", "code": code, "clientId": artist, "index": 0})
        word = room["hiddenArtist"]["secretWord"]
        for pid in ("gr-a", "gr-b", "gr-c"):
            if pid == artist:
                continue
            status, body = app_mod.handle_action({"type": "submit_answer", "code": code, "clientId": pid, "answer": word})
            self.assertEqual((status, body["outcome"]), (200, "correct"))
            self.assertNotIn("room", body)
        self.assertNotEqual(room["phase"], Phases.WRITING)


if __name__ == "__main__":
    unittest.main()
