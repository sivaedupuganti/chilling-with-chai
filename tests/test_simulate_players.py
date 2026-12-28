"""Tests for Staging Simulate Players (issue #182): guards, capacity, bot parity, and lobby UI."""

import os
import shutil
import subprocess
import unittest
from unittest import mock

from server import app as app_mod
from server.game_logic import Phases, serialize_room_for_client
from tests.frontend import PUBLIC


class TestSimulatePlayersBackend(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"APP_ENV": "staging", "K_SERVICE": ""})
        env.start()
        self.addCleanup(env.stop)

    def _create_room(self, game_id="great-minds", host_id="host-sim", is_preview=False):
        _, created = app_mod.handle_action(
            {"type": "create_room", "gameId": game_id, "clientId": host_id, "testRoom": True}
        )
        code = created["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        room = app_mod.rooms[code]
        if is_preview:
            room["isPreview"] = True
        return code, room

    def _act(self, code, action, client_id="host-sim", **extra):
        return app_mod.handle_action({"type": action, "code": code, "clientId": client_id, **extra})

    def test_add_bots_rejected_on_production(self):
        code, room = self._create_room("great-minds")
        with mock.patch.dict(os.environ, {"APP_ENV": "production", "K_SERVICE": ""}):
            status, body = self._act(code, "add_bots", count=2)
        self.assertEqual(status, 403)
        self.assertEqual(body["message"], "Simulated players are only available in Staging.")
        self.assertEqual(len(room["players"]), 0)

    def test_add_bots_rejected_for_non_host_on_staging_and_preview(self):
        for is_preview, env_name in ((False, "staging"), (True, "production")):
            with self.subTest(is_preview=is_preview, env=env_name):
                code, room = self._create_room("great-minds", is_preview=is_preview)
                self._act(code, "join_room", client_id="guest-1", name="Guest")
                with mock.patch.dict(os.environ, {"APP_ENV": env_name, "K_SERVICE": ""}):
                    status, body = self._act(code, "add_bots", client_id="guest-1", count=2)
                self.assertEqual(status, 403)
                self.assertEqual(body["message"], "Only the host can add simulated players.")
                self.assertEqual(len(room["players"]), 1)

    def test_add_bots_staging_and_preview_naming_and_capacity(self):
        # Preview works even when APP_ENV=production
        p_code, p_room = self._create_room("great-minds", is_preview=True)
        with mock.patch.dict(os.environ, {"APP_ENV": "production", "K_SERVICE": ""}):
            status, body = self._act(p_code, "add_bots", count=2)
        self.assertEqual(status, 200)
        self.assertEqual(body["addedCount"], 2)
        self.assertEqual([p["name"] for p in p_room["players"]], ["Bot Maya", "Bot Leo"])

        # Staging fills Bot Maya, Bot Leo, Bot Sam, Bot Zoe, Bot 5, Bot 6... up to maxPlayers
        code, room = self._create_room("great-minds")
        room["maxPlayers"] = 7

        s1, b1 = self._act(code, "add_bots", count=2)
        self.assertEqual(s1, 200)
        self.assertEqual(b1["addedCount"], 2)
        self.assertEqual(b1["room"]["maxPlayers"], 7)
        self.assertEqual([p["name"] for p in room["players"]], ["Bot Maya", "Bot Leo"])

        s2, b2 = self._act(code, "add_bots", count=2)
        self.assertEqual(s2, 200)
        self.assertEqual(b2["addedCount"], 2)
        self.assertEqual([p["name"] for p in room["players"]], ["Bot Maya", "Bot Leo", "Bot Sam", "Bot Zoe"])

        s3, b3 = self._act(code, "add_bots", count=2)
        self.assertEqual(s3, 200)
        self.assertEqual(b3["addedCount"], 2)
        self.assertEqual(
            [p["name"] for p in room["players"]],
            ["Bot Maya", "Bot Leo", "Bot Sam", "Bot Zoe", "Bot 5", "Bot 6"],
        )

        # Only 1 slot remains -> adds 1 bot ("Bot 7")
        s4, b4 = self._act(code, "add_bots", count=2)
        self.assertEqual(s4, 200)
        self.assertEqual(b4["addedCount"], 1)
        self.assertEqual(room["players"][-1]["name"], "Bot 7")
        self.assertEqual(len(room["players"]), 7)

        # Room full -> 409 with exact message
        s5, b5 = self._act(code, "add_bots", count=2)
        self.assertEqual(s5, 409)
        self.assertEqual(b5["message"], "This room is full (7 players max).")
        self.assertEqual(len(room["players"]), 7)

    def test_add_bots_scales_to_40_players(self):
        code, room = self._create_room("great-minds")
        for _ in range(20):
            status, body = self._act(code, "add_bots", count=2)
            self.assertEqual(status, 200)
            self.assertEqual(body["addedCount"], 2)
        self.assertEqual(len(room["players"]), 40)
        self.assertEqual(len({p["name"] for p in room["players"]}), 40)
        self.assertEqual(len({p["id"] for p in room["players"]}), 40)
        status, body = self._act(code, "add_bots", count=2)
        self.assertEqual(status, 409)
        self.assertEqual(body["message"], "This room is full (40 players max).")

    def test_add_bots_resumes_paused_room_via_update_waiting(self):
        code, room = self._create_room("great-minds")
        self._act(code, "join_room", client_id="host-sim", name="Host")
        self._act(code, "join_room", client_id="p-2", name="Guest")
        self.assertEqual(self._act(code, "start_game")[0], 200)
        self._act(code, "leave_room", client_id="p-2")
        self.assertTrue(room.get("waitingForPlayers"))

        status, body = self._act(code, "add_bots", count=2)
        self.assertEqual(status, 200)
        self.assertEqual(body["addedCount"], 2)
        self.assertFalse(room.get("waitingForPlayers"))
        self.assertEqual(room["phase"], Phases.WRITING)
        bots = [p for p in room["players"] if p.get("isBot")]
        self.assertEqual(len(bots), 2)
        self.assertTrue(all(b.get("locked") for b in bots))

    def test_quick_bluff_bots_auto_vote_on_reveal_now_and_timer_expiry(self):
        for trigger in ("reveal_now", "timer_expiry"):
            with self.subTest(trigger=trigger):
                code, room = self._create_room("quick-bluff")
                self._act(code, "join_room", client_id="host-sim", name="Host")
                self.assertEqual(self._act(code, "add_bots", count=2)[0], 200)
                self.assertEqual(self._act(code, "start_game")[0], 200)
                self.assertEqual(room["phase"], Phases.WRITING)

                # Host intentionally does not submit yet; transition via reveal_now or timer expiry
                if trigger == "reveal_now":
                    self.assertEqual(self._act(code, "reveal_now")[0], 200)
                else:
                    room["roundEndsAt"] = 1
                    ev = app_mod._expire_room_timer(room, now_ms=10)
                    self.assertEqual(ev, "voting_started")

                self.assertEqual(room["phase"], Phases.VOTING)
                bots = [p for p in room["players"] if p.get("isBot")]
                self.assertEqual(len(bots), 2)
                entries_by_id = {e["id"]: e for e in room["voteEntries"]}
                for bot in bots:
                    self.assertTrue(bot.get("vote"), f"Bot {bot['name']} should have voted on {trigger}")
                    self.assertNotEqual(entries_by_id[bot["vote"]]["playerId"], bot["id"])

                # Verify SSE privacy invariant during voting: author playerId and votes stay hidden
                view = serialize_room_for_client(room, "host-sim")
                for entry in view["voteEntries"]:
                    self.assertEqual(entry["playerId"], "")
                    self.assertEqual(entry["votes"], 0)

    def test_imposter_bots_submit_clues_and_non_self_votes_preserving_privacy(self):
        for trigger in ("imp_start_voting", "timer_expiry"):
            with self.subTest(trigger=trigger):
                code, room = self._create_room("imposter-word")
                self._act(code, "join_room", client_id="host-sim", name="Host")
                self.assertEqual(self._act(code, "add_bots", count=2)[0], 200)
                self.assertEqual(self._act(code, "start_game")[0], 200)
                self.assertEqual(room["phase"], Phases.WRITING)

                imp = room["imposter"]
                self.assertEqual(imp["subPhase"], "clues")
                bots = [p for p in room["players"] if p.get("isBot")]
                self.assertEqual(len(bots), 2)
                for bot in bots:
                    clue = imp["clues"].get(bot["id"], "")
                    self.assertTrue(clue)
                    self.assertEqual(len(clue.split()), 1)
                    self.assertNotEqual(clue.lower(), imp["secretWord"].lower())

                # Privacy check during clues: TV spectator and imposter do not receive secretWord
                tv_view = serialize_room_for_client(room, "tv-spectator")["imposter"]
                self.assertEqual(tv_view["secretWord"], "")
                self.assertEqual(tv_view["imposterIds"], [])
                imp_id = imp["imposterIds"][0]
                self.assertEqual(serialize_room_for_client(room, imp_id)["imposter"]["secretWord"], "")

                if trigger == "imp_start_voting":
                    self.assertEqual(self._act(code, "imp_start_voting")[0], 200)
                else:
                    room["roundEndsAt"] = 1
                    ev = app_mod._expire_room_timer(room, now_ms=10)
                    self.assertEqual(ev, "voting_started")

                self.assertEqual(room["phase"], Phases.VOTING)
                self.assertEqual(imp["subPhase"], "voting")
                for bot in bots:
                    voted_for = imp["votes"].get(bot["id"], "")
                    self.assertTrue(voted_for, f"Bot {bot['name']} should have voted on {trigger}")
                    self.assertNotEqual(voted_for, bot["id"])

                # Privacy check during voting: votes and voteCounts stay hidden until tally
                vote_view = serialize_room_for_client(room, "host-sim")["imposter"]
                self.assertEqual(vote_view["votes"], {})
                self.assertEqual(vote_view["voteCounts"], {})
                self.assertEqual(vote_view["votedCount"], 2)

                # Host votes to complete voting and reach reveal or last_chance -> skip -> reveal
                target = bots[0]["id"]
                self.assertEqual(self._act(code, "imp_cast_vote", targetId=target)[0], 200)
                if room["imposter"]["subPhase"] == "last_chance":
                    self.assertEqual(self._act(code, "imp_skip_guess")[0], 200)
                self.assertIn(room["phase"], (Phases.REVEAL, Phases.FINISHED))

    def test_simulation_parity_across_all_games(self):
        # Code Rush: 2 taps add 4 bots across Red/Blue, shuffle teams assigns roles, game starts
        for gid in ("english-codenames", "telugu-codenames"):
            with self.subTest(gid):
                code, room = self._create_room(gid)
                self.assertEqual(self._act(code, "add_bots", count=2)[0], 200)
                self.assertEqual(self._act(code, "add_bots", count=2)[0], 200)
                self.assertEqual(len(room["players"]), 4)
                self.assertEqual(self._act(code, "cn_randomize_teams")[0], 200)
                self.assertEqual(self._act(code, "start_game")[0], 200)
                self.assertEqual(room["phase"], Phases.WRITING)
                # Privacy: TV host without Spymaster role cannot see key
                tv_cn = serialize_room_for_client(room, "host-sim")["codenames"]
                self.assertFalse(tv_cn["viewerCanSeeKey"])
                self.assertEqual(tv_cn["hints"], [])

        # Standard games: 1-2 taps add bots, start_game plays through to scoring
        for gid, taps in (
            ("great-minds", 1),
            ("trivia-showdown", 1),
            ("starshot", 1),
            ("most-likely-to", 2),
            ("mind-dial", 1),
        ):
            with self.subTest(gid):
                code, room = self._create_room(gid)
                for _ in range(taps):
                    self.assertEqual(self._act(code, "add_bots", count=2)[0], 200)
                self.assertEqual(self._act(code, "start_game")[0], 200)
                self.assertEqual(self._act(code, "reveal_now")[0], 200)
                if room["phase"] == Phases.REVEAL:
                    self.assertEqual(self._act(code, "lock_scores")[0], 200)
                self.assertIn(room["phase"], (Phases.SCORED, Phases.FINISHED))


class TestSimulatePlayersFrontend(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_lobby_button_gating_and_click_toast_across_all_renderers(self):
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");

            let sentActions = [];
            let toasts = [];
            let nextActionResponse = { ok: true, addedCount: 2 };
            let clickHandler = null;
            let mockBtn = null;

            const context = vm.createContext({
              state: {
                clientId: "host-1",
                room: null,
                serverInfo: { isStaging: false },
                themes: {},
                arcadeGames: [],
              },
              esc: (s) => String(s ?? ""),
              initials: (s) => String(s || "?").slice(0, 2).toUpperCase(),
              getMe: () => null,
              loadSession: () => ({ lastName: "" }),
              saveSession: () => {},
              buildJoinUrl: (code) => `https://example.test/?room=${code}`,
              renderShareLinkBlock: () => "<div>share</div>",
              renderHostGuide: () => "",
              renderTriviaModifierPills: () => "",
              renderMostLikelyRounds: () => "",
              renderMindDialSettings: () => "",
              renderAfterGame: () => "",
              bindAfterGameEvents: () => {},
              bindShareLinkEvents: () => {},
              findGameRules: () => null,
              getTriviaTeamIds: () => ["red", "blue"],
              TEAM_META: {
                red: { icon: "R", label: "Red", tint: "tint-red" },
                blue: { icon: "B", label: "Blue", tint: "tint-blue" },
              },
              showToast: (msg, isErr) => toasts.push({ msg, isErr: Boolean(isErr) }),
              sendAction: async (payload) => {
                sentActions.push(payload);
                return nextActionResponse;
              },
              render: () => {},
              window: {
                addEventListener: () => {},
                renderQRSvg: () => "<svg></svg>",
              },
              document: {
                getElementById: (id) => (id === "btn-add-bots" ? mockBtn : null),
                querySelectorAll: () => [],
              },
            });

            const sources = JSON.parse(fs.readFileSync(0, "utf8"));
            for (const src of sources) {
              vm.runInContext(src, context);
            }

            const baseRoom = {
              code: "SIMU",
              gameId: "great-minds",
              gameTitle: "Think Alike",
              gameIcon: "🧠",
              gameTagline: "Match minds",
              template: "blank-slate",
              phase: "lobby",
              minPlayers: 2,
              maxPlayers: 40,
              isHost: true,
              isPreview: false,
              settings: { timerSeconds: 30, targetScore: 25 },
              players: [],
              imposter: { packs: [{ id: "mix", name: "Mix", icon: "🎲", count: 10 }] },
            };

            const renderAllHostLobbies = (room) => [
              context.renderLobby(room),
              context.renderCodenamesLobby({ ...room, gameId: "english-codenames", template: "codenames", minPlayers: 4 }),
              context.renderImposterLobby({ ...room, gameId: "imposter-word", template: "imposter", minPlayers: 3 }),
            ];

            const renderAllPlayerLobbies = (room) => [
              context.renderLobby({ ...room, isHost: false }),
              context.renderCodenamesLobby({ ...room, isHost: false, gameId: "english-codenames", template: "codenames", minPlayers: 4 }),
              context.renderImposterLobby({ ...room, isHost: false, gameId: "imposter-word", template: "imposter", minPlayers: 3 }),
            ];

            // 1. Production (isStaging=false, isPreview=false): absent everywhere
            context.state.serverInfo = { isStaging: false };
            for (const html of [...renderAllHostLobbies(baseRoom), ...renderAllPlayerLobbies(baseRoom)]) {
              assert.ok(!html.includes('id="btn-add-bots"'), "Button must be absent on Production");
            }

            // 2. Staging (isStaging=true): present in all host lobbies, absent in all non-host lobbies
            context.state.serverInfo = { isStaging: true };
            for (const html of renderAllHostLobbies(baseRoom)) {
              assert.ok(html.includes('id="btn-add-bots"'), "Host lobby on Staging must render #btn-add-bots");
              assert.ok(html.includes('class="btn btn-ghost btn-sm"'), "Button must use quiet .btn.btn-ghost.btn-sm");
              assert.ok(html.includes(">Simulate Players</button>"), "Button copy must be exact");
              assert.ok(!html.includes('id="btn-add-bots" type="button" class="btn btn-ghost btn-sm" disabled'), "Not disabled when below max");
            }
            for (const html of renderAllPlayerLobbies(baseRoom)) {
              assert.ok(!html.includes('id="btn-add-bots"'), "Non-host player lobby must NEVER show #btn-add-bots");
              assert.ok(!html.includes("🤖 + Simulate Players"), "Stray non-host bot button must be removed");
            }

            // 3. Full room (40/40): button is rendered disabled
            const fullPlayers = Array.from({ length: 40 }, (_, i) => ({
              id: `p-${i}`,
              name: `Bot ${i + 1}`,
              color: "#6366f1",
              connected: true,
              team: i % 2 ? "blue" : "red",
              cnRole: i < 2 ? "spymaster" : "operative",
            }));
            for (const html of renderAllHostLobbies({ ...baseRoom, players: fullPlayers, maxPlayers: 40 })) {
              assert.ok(
                html.includes('id="btn-add-bots" type="button" class="btn btn-ghost btn-sm" disabled>Simulate Players</button>'),
                "Button must be disabled when room is at maxPlayers"
              );
            }

            // 4. Preview room on Production: host sees button, non-host never sees button
            context.state.serverInfo = { isStaging: false };
            const previewRoom = { ...baseRoom, isPreview: true };
            for (const html of renderAllHostLobbies(previewRoom)) {
              assert.ok(html.includes('id="btn-add-bots"'), "Host preview lobby must render #btn-add-bots");
            }
            for (const html of renderAllPlayerLobbies(previewRoom)) {
              assert.ok(!html.includes('id="btn-add-bots"'), "Non-host preview lobby must NOT render #btn-add-bots");
            }

            // 5. Click handler sends add_bots count=2 and shows singular/plural toasts cleanly
            async function runClickTests() {
              context.state.room = { ...baseRoom, maxPlayers: 40, players: [] };
              mockBtn = {
                disabled: false,
                isConnected: true,
                addEventListener: (evt, cb) => {
                  assert.equal(evt, "click");
                  clickHandler = cb;
                },
              };
              context.bindSimulatePlayersButton();
              assert.equal(typeof clickHandler, "function");

              nextActionResponse = { ok: true, addedCount: 2 };
              await clickHandler();
              assert.equal(sentActions[0].type, "add_bots");
              assert.equal(sentActions[0].count, 2);
              assert.equal(toasts[0].msg, "Added 2 simulated players");
              assert.equal(toasts[0].isErr, false);
              assert.equal(mockBtn.disabled, false);

              nextActionResponse = { ok: true, addedCount: 1 };
              await clickHandler();
              assert.equal(toasts[1].msg, "Added 1 simulated player");

              // Error response -> no false success toast
              nextActionResponse = null;
              await clickHandler();
              assert.equal(toasts.length, 2);
            }

            runClickTests().catch((err) => {
              console.error(err);
              process.exit(1);
            });
        """
        import json

        sources = [
            (PUBLIC / "room.js").read_text(encoding="utf-8"),
            (PUBLIC / "codenames.js").read_text(encoding="utf-8"),
            (PUBLIC / "imposter.js").read_text(encoding="utf-8"),
        ]
        result = subprocess.run(
            ["node", "-e", harness],
            input=json.dumps(sources),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_codenames_and_imposter_bind_simulate_players_button(self):
        codenames_js = (PUBLIC / "codenames.js").read_text(encoding="utf-8")
        imposter_js = (PUBLIC / "imposter.js").read_text(encoding="utf-8")
        self.assertIn("bindSimulatePlayersButton();", codenames_js)
        self.assertIn("bindSimulatePlayersButton();", imposter_js)


if __name__ == "__main__":
    unittest.main()
