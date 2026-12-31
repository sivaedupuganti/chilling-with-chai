"""A host who leaves can say who hosts next, and everyone can tell who it is (#266)."""

import queue
import unittest
from unittest import mock

from server import app as app_mod
from server.identity import public_id

HOST, ASHA, BEN = ("host-000000000000", "asha-000000000000", "ben-0000000000000")


class HostHandoverTests(unittest.TestCase):
    def setUp(self):
        _, created = app_mod.handle_action({"type": "create_room", "gameId": "great-minds", "clientId": HOST, "testRoom": True})
        self.code = created["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        self.addCleanup(app_mod.subscribers.pop, self.code, None)
        for client, name in ((ASHA, "Asha"), (BEN, "Ben")):
            self._act("join_room", client, name=name)
        app_mod.subscribers[self.code] = [(c, queue.Queue()) for c in (HOST, ASHA, BEN)]
        self.room = app_mod.rooms[self.code]

    def _act(self, action, client, **extra):
        return app_mod.handle_action({"type": action, "code": self.code, "clientId": client, **extra})

    def test_the_chosen_player_takes_over(self):
        self._act("leave_room", HOST, playerId=public_id(BEN))
        self.assertEqual(self.room["hostId"], BEN)
        view = app_mod.room_view(self.room, ASHA)
        self.assertEqual(view["hostRef"], public_id(BEN))
        self.assertIn(view["hostRef"], [p["id"] for p in view["players"]])
        self.assertNotIn(BEN, str(view))

    def test_a_choice_who_is_not_there_is_ignored(self):
        self._act("leave_room", HOST, playerId="nobody-0000000000")
        self.assertIn(self.room["hostId"], (ASHA, BEN))

    def test_only_the_host_can_choose(self):
        self._act("leave_room", ASHA, playerId=public_id(BEN))
        self.assertEqual(self.room["hostId"], HOST)

    def test_a_silent_host_is_replaced_though_the_stream_is_open(self):
        self.addCleanup(app_mod.host_seen.pop, self.code, None)
        with mock.patch.object(app_mod.time, "monotonic", return_value=1000.0):
            self._act("host_alive", HOST)
        with mock.patch.object(app_mod.time, "monotonic", return_value=1000.0 + app_mod.HOST_SILENT_SECONDS - 1):
            app_mod.drop_silent_host(self.room)
        self.assertEqual(self.room["hostId"], HOST)
        with mock.patch.object(app_mod.time, "monotonic", return_value=1000.0 + app_mod.HOST_SILENT_SECONDS):
            app_mod.drop_silent_host(self.room)
        self.assertIn(self.room["hostId"], (ASHA, BEN))
        # The screen that hosted can still come back.
        self.assertEqual(self._act("rejoin", HOST)[1]["type"], "state")

    def test_a_room_whose_host_never_reported_is_left_alone(self):
        app_mod.drop_silent_host(self.room)
        self.assertEqual(self.room["hostId"], HOST)


if __name__ == "__main__":
    unittest.main()
