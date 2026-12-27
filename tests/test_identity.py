"""No browser receives another player's clientId: it is the key to that player."""

import json
import queue
import unittest
import uuid

from server import app as app_mod
from server.identity import public_id


class TestKeysStayPrivate(unittest.TestCase):
    def setUp(self):
        self.host, self.asha, self.ben = (str(uuid.uuid4()) for _ in range(3))
        self.keys = [self.host, self.asha, self.ben]
        _, made = app_mod.handle_action({"type": "create_room", "clientId": self.host, "testRoom": True})
        self.code = made["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        self.addCleanup(app_mod.subscribers.pop, self.code, None)
        self.streams = {}
        for key in self.keys:
            self.streams[key] = queue.Queue()
            app_mod.subscribers.setdefault(self.code, []).append((key, self.streams[key]))
        self.views = {key: self.act(key, "join_room", name=name)[1]["room"] for key, name in ((self.asha, "Asha"), (self.ben, "Ben"))}

    def act(self, key, action, **data):
        return app_mod.handle_action({"type": action, "clientId": key, "code": self.code, **data})

    def assert_no_other_key(self, viewer, sent):
        text = json.dumps(sent)
        for key in self.keys:
            if key != viewer:
                self.assertNotIn(key, text)

    def test_others_are_seen_under_a_public_id(self):
        self.act(self.host, "start_game")
        self.act(self.asha, "submit_answer", answer="tea")
        for viewer, stream in self.streams.items():
            while not stream.empty():
                self.assert_no_other_key(viewer, stream.get())
        view = self.act(self.ben, "rejoin")[1]["room"]
        self.assert_no_other_key(self.ben, view)
        self.assertEqual({p["id"] for p in view["players"]}, {self.ben, public_id(self.asha)})

    def test_a_public_id_cannot_act_for_its_player(self):
        status, _ = self.act(public_id(self.host), "start_game")
        self.assertEqual(status, 403)

    def test_the_host_can_still_name_a_player(self):
        self.act(self.host, "kick_player", playerId=public_id(self.asha))
        room = app_mod.rooms[self.code]
        self.assertEqual([p["id"] for p in room["players"]], [self.ben])
        self.assert_no_other_key(self.ben, self.act(self.ben, "rejoin")[1])

    def test_most_likely_vote_with_an_id_from_the_voters_view(self):
        _, made = app_mod.handle_action({"type": "create_room", "clientId": self.host, "gameId": "most-likely-to", "testRoom": True})
        self.code = made["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        for key, name in ((self.asha, "Asha"), (self.ben, "Ben"), (str(uuid.uuid4()), "Cy")):
            view = self.act(key, "join_room", name=name)[1]["room"]
        self.act(self.host, "start_game")
        view = self.act(self.asha, "rejoin")[1]["room"]
        ben = next(p["id"] for p in view["players"] if p["name"] == "Ben")
        self.act(self.asha, "submit_answer", answer=ben)
        voter = next(p for p in app_mod.rooms[self.code]["players"] if p["id"] == self.asha)
        self.assertEqual(voter["vote"], self.ben)


if __name__ == "__main__":
    unittest.main()
