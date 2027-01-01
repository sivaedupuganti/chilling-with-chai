"""Who may change a running game, and how the server handles a request's body."""

import socket
import threading
import unittest

from server.app import GreatMindsHandler, ArcadeHTTPServer, handle_action, rooms
from server.game_logic import codenames_guess_card
from server.store import store


def act(code, kind, client="host", **extra):
    return handle_action({"type": kind, "code": code, "clientId": client, **extra})


def make_room(game_id, players=4):
    _, made = handle_action({"type": "create_room", "clientId": "host", "gameId": game_id, "joinAsPlayer": True, "name": "Host"})
    for i in range(1, players):
        act(made["code"], "join_room", f"p{i}", name=f"P{i}")
    return made["code"]


class TestHostControls(unittest.TestCase):
    def test_only_host_skips_or_ends_a_round_in_every_game(self):
        for game in store.list_public_games():
            code = make_room(game["id"])
            try:
                for kind in ("skip_prompt", "reveal_now"):
                    for sender in ("p1", "stranger"):
                        with self.subTest(game=game["id"], kind=kind, sender=sender):
                            self.assertEqual(act(code, kind, sender)[0], 403)
            finally:
                rooms.pop(code, None)


class TestCodeRushRoles(unittest.TestCase):
    def setUp(self):
        game = next(g for g in store.list_public_games() if g["template"] == "codenames")
        self.code = make_room(game["id"])
        for pid, team, role in (("host", "red", "spymaster"), ("p1", "red", "operative"),
                                ("p2", "blue", "spymaster"), ("p3", "blue", "operative")):
            act(self.code, "cn_set_role", playerId=pid, team=team, cnRole=role)
        self.assertEqual(act(self.code, "start_game")[0], 200)
        self.room = rooms[self.code]

    def tearDown(self):
        rooms.pop(self.code, None)

    def player(self, pid):
        return next(p for p in self.room["players"] if p["id"] == pid)

    def test_players_cannot_change_role_during_a_game(self):
        self.assertEqual(act(self.code, "cn_set_role", "p1", team="red", cnRole="spymaster")[0], 403)
        self.assertEqual(self.player("p1")["cnRole"], "operative")

    def test_former_spymaster_cannot_guess_in_that_game(self):
        self.assertEqual(act(self.code, "cn_set_role", playerId="p3", team="blue", cnRole="spymaster")[0], 200)
        cn = self.room["codenames"]
        cn["turn"], cn["turnPhase"] = "blue", "guess"
        self.assertIsNone(codenames_guess_card(self.room, "p2", 0))
        act(self.code, "cn_randomize_teams")
        cn["turn"], cn["turnPhase"] = self.player("p2")["team"], "guess"
        self.assertIsNone(codenames_guess_card(self.room, "p2", 0))

    def test_spymaster_who_left_or_was_removed_cannot_guess_after_rejoining(self):
        for kind, client, extra in (("leave_room", "p2", {}), ("kick_player", "host", {"playerId": "p2"})):
            with self.subTest(kind=kind):
                rooms.pop(self.code, None)
                self.setUp()
                for i in (4, 5):
                    act(self.code, "join_room", f"p{i}", name=f"P{i}")
                self.assertEqual(act(self.code, kind, client, **extra)[0], 200)
                self.assertEqual(act(self.code, "join_room", "p2", name="P2")[0], 200)
                cn = self.room["codenames"]
                cn["turn"], cn["turnPhase"] = self.player("p2")["team"], "guess"
                self.assertIsNone(codenames_guess_card(self.room, "p2", 0))


class TestUnreadBodies(unittest.TestCase):
    def setUp(self):
        self.server = ArcadeHTTPServer(("127.0.0.1", 0), GreatMindsHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def send(self, raw):
        with socket.create_connection(("127.0.0.1", self.server.server_address[1]), timeout=5) as s:
            s.sendall(raw)
            s.shutdown(socket.SHUT_WR)
            got = b""
            try:
                while True:
                    part = s.recv(65536)
                    if not part:
                        break
                    got += part
            except ConnectionResetError:
                pass
        return got

    def test_one_request_gets_one_answer(self):
        inner = b"GET /api/health HTTP/1.1\r\nHost: localhost\r\n\r\n"
        length = b"Content-Length: %d\r\n" % len(inner)
        for head in (
            b"GET /api/health HTTP/1.1\r\nHost: localhost\r\n" + length,
            b"POST /api/action HTTP/1.1\r\nHost: localhost\r\nOrigin: http://other.invalid\r\n" + length,
            b"POST /api/action HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n",
        ):
            with self.subTest(head=head.split(b"\r\n")[0]):
                self.assertEqual(self.send(head + b"\r\n" + inner).count(b"HTTP/1.1 "), 1)

    def test_connection_stays_open_after_a_body_that_was_read(self):
        post = b"POST /api/action HTTP/1.1\r\nHost: localhost\r\nContent-Length: 2\r\n\r\n{}"
        self.assertEqual(self.send(post + post).count(b"HTTP/1.1 "), 2)
