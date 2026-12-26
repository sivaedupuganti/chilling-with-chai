"""Unit tests for the Admin Analytics view & endpoints (/admin, /api/analytics/*)."""

import io
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import server.app as app_mod
from server.store import ADMIN_EMAIL, ArcadeStore


class TestAdminAnalytics(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.test_store = ArcadeStore(Path(self._tmp.name) / "arcade.json")
        self._orig_store = app_mod.store
        self._orig_invite = app_mod.ADMIN_INVITE_CODE
        self._orig_google_id = app_mod.GOOGLE_CLIENT_ID
        app_mod.store = self.test_store
        app_mod.ADMIN_INVITE_CODE = "CHAI-ADMIN-TEST-99"
        app_mod.GOOGLE_CLIENT_ID = ""

    def tearDown(self):
        app_mod.store = self._orig_store
        app_mod.ADMIN_INVITE_CODE = self._orig_invite
        app_mod.GOOGLE_CLIENT_ID = self._orig_google_id
        self._tmp.cleanup()

    def _invoke(self, method: str, path: str, body=None, headers=None):
        h = app_mod.GreatMindsHandler.__new__(app_mod.GreatMindsHandler)
        h.path = path
        h.headers = {"Host": "localhost:3000", "User-Agent": "Mozilla/5.0"}
        if headers:
            h.headers.update(headers)
        h.client_address = ("127.0.0.1", 12345)
        h._status = None
        h._resp_headers = {}
        h.wfile = io.BytesIO()
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            h.headers["Content-Length"] = str(len(raw))
            h.rfile = io.BytesIO(raw)
        else:
            h.rfile = io.BytesIO(b"")
        h.send_response = lambda code: setattr(h, "_status", code)
        h.send_header = lambda k, v: h._resp_headers.__setitem__(k, v)
        h.end_headers = lambda: None
        if method == "GET":
            h.do_GET()
        else:
            h.do_POST()
        return h._status, h.wfile.getvalue().decode("utf-8"), h._resp_headers

    def test_store_analytics_summary_aggregation(self):
        today = date(2026, 12, 25)
        self.test_store.record_game_activity("great-minds", rooms=3, players=25, rounds=12, today=today)
        self.test_store.record_game_activity("starshot", rooms=2, players=18, rounds=8, today=today - timedelta(days=2))
        self.test_store.record_game_activity("trivia-showdown", rooms=1, players=10, rounds=5, today=today - timedelta(days=15))

        res = self.test_store.get_analytics_summary(days=30, today=today)
        self.assertEqual(len(res["timeline"]), 30)
        self.assertEqual(res["summary"]["today"]["rooms"], 3)
        self.assertEqual(res["summary"]["today"]["players"], 25)
        self.assertEqual(res["summary"]["today"]["rounds"], 12)
        self.assertEqual(res["summary"]["last7d"]["players"], 43)
        self.assertEqual(res["summary"]["last30d"]["players"], 53)
        self.assertEqual(res["summary"]["peakDailyPlayers"], 25)
        self.assertEqual(res["summary"]["peakDailyDate"], "2026-12-25")

        gm = next(g for g in res["games"] if g["id"] == "great-minds")
        self.assertEqual(gm["today"]["players"], 25)
        self.assertEqual(gm["last7d"]["rooms"], 3)

    def test_admin_auth_guard_login_and_overview(self):
        # 1. SPA routes serve index.html with admin.js
        for spa_path in ("/admin", "/analytics"):
            st, html, _ = self._invoke("GET", spa_path)
            self.assertEqual(st, 200)
            self.assertIn("admin.js", html)

        # 2. Overview rejects unauthenticated requests
        st_unauth, _, _ = self._invoke("GET", "/api/analytics/overview")
        self.assertEqual(st_unauth, 401)

        # 3. Config reports passcodeEnabled=True and authenticated=False
        st_cfg, cfg_raw, _ = self._invoke("GET", "/api/analytics/config")
        self.assertEqual(st_cfg, 200)
        cfg = json.loads(cfg_raw)
        self.assertTrue(cfg["passcodeEnabled"])
        self.assertFalse(cfg["authenticated"])

        # 4. Bad passcode rejected
        st_bad, _, _ = self._invoke("POST", "/api/analytics/login", body={"code": "WRONG"})
        self.assertEqual(st_bad, 401)

        # 5. Valid admin passcode succeeds and sets HttpOnly cookie + token
        st_ok, ok_raw, ok_hdrs = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        self.assertEqual(st_ok, 200)
        login_data = json.loads(ok_raw)
        self.assertEqual(login_data["user"]["email"], ADMIN_EMAIL)
        self.assertEqual(login_data["user"]["role"], "admin")
        token = login_data["token"]
        self.assertIn("chai_admin_session=", ok_hdrs.get("Set-Cookie", ""))
        self.assertIn("SameSite=Lax", ok_hdrs.get("Set-Cookie", ""))
        self.assertIn("overview", login_data)
        self.assertEqual(login_data["overview"]["health"]["status"], "ok")

        # 6. Create an active live room and fetch authenticated overview (via Cookie AND Bearer)
        st_room, created = app_mod.handle_action({"type": "create_room", "clientId": "host-an", "gameId": "great-minds"})
        self.assertEqual(st_room, 200)
        code = created["code"]
        try:
            app_mod.handle_action({"type": "join_room", "clientId": "p1", "code": code, "name": "Maya"})
            app_mod.handle_action({"type": "join_room", "clientId": "p2", "code": code, "name": "Leo"})

            st_ov, ov_raw, _ = self._invoke(
                "GET",
                "/api/analytics/overview?days=14",
                headers={"Cookie": f"chai_admin_session={token}"},
            )
            self.assertEqual(st_ov, 200)
            ov = json.loads(ov_raw)
            self.assertEqual(ov["health"]["status"], "ok")
            self.assertIn("deployment", ov)
            self.assertTrue(ov["deployment"]["stagingUrl"].startswith("https://"))
            self.assertTrue(ov["deployment"]["productionUrl"].startswith("https://"))
            self.assertGreaterEqual(ov["health"]["activeRooms"], 1)
            self.assertGreaterEqual(ov["health"]["activePlayers"], 2)
            self.assertEqual(len(ov["timeline"]), 14)
            live_entry = next((r for r in ov["liveRooms"] if r["code"] == code), None)
            self.assertIsNotNone(live_entry)
            self.assertEqual(live_entry["playerCount"], 2)
            gm_row = next(g for g in ov["games"] if g["id"] == "great-minds")
            self.assertGreaterEqual(gm_row["liveRooms"], 1)

            # Manual ranking refresh endpoint works for admin
            st_ref, _, _ = self._invoke(
                "POST",
                "/api/analytics/refresh-ranking",
                body={},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_ref, 200)

            # 7. Production -> Staging multi-PR subset publish approval workflow
            fake_staging_health = {
                "status": "ok",
                "environment": "staging",
                "revision": "great-minds-staging-00004-multi",
                "gitRef": "staging-preview",
                "gitSha": "abcdef1234567890",
                "stagedPrNumbers": [3, 4, 7],
            }
            fake_open_prs = {
                "githubOk": True,
                "repo": "sivaedupuganti/chilling-with-chai",
                "pullRequests": [
                    {"number": 3, "title": "Dark mode", "branch": "fix/issue-1", "sha": "aaa1111", "draft": False},
                    {"number": 4, "title": "Leave room", "branch": "fix/issue-2", "sha": "bbb2222", "draft": False},
                    {"number": 7, "title": "Fix timer", "branch": "fix/issue-7", "sha": "ccc3333", "draft": False},
                ],
            }
            fake_merged_prs = {
                "githubOk": True,
                "repo": "sivaedupuganti/chilling-with-chai",
                "pullRequests": [],
            }
            with mock.patch.dict(
                os.environ,
                {
                    "APP_ENV": "production",
                    "K_REVISION": "great-minds-00099-prod",
                },
                clear=False,
            ), mock.patch.object(
                app_mod, "fetch_staging_health", return_value=fake_staging_health
            ), mock.patch.object(
                app_mod.feedback_service, "list_open_pull_requests", return_value=fake_open_prs
            ), mock.patch.object(
                app_mod.feedback_service, "list_merged_pull_requests", return_value=fake_merged_prs
            ), mock.patch.object(
                app_mod.feedback_service, "list_closed_issues", return_value={"issues": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}
            ):
                # Unauthenticated promotion mutation must be rejected
                st_unauth_p, _, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "approve_pr", "prNumber": 3},
                )
                self.assertEqual(st_unauth_p, 401)

                # Reject approving a PR not currently deployed on Staging
                st_unstaged, _, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "approve_pr", "prNumber": 99},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(st_unstaged, 400)

                # Approve only a subset of staged PRs (#3 and #7, leaving #4 held)
                st_p3, _, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "approve_pr", "prNumber": 3, "branch": "fix/issue-1", "title": "Dark mode"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(st_p3, 200)

                st_p7, app_raw, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "approve_pr", "prNumber": 7, "branch": "fix/issue-7", "title": "Fix timer"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(st_p7, 200)
                app_ov = json.loads(app_raw)
                self.assertFalse(app_ov["deployment"]["isStaging"])
                self.assertEqual(app_ov["deployment"]["stagedPrNumbers"], [3, 4, 7])
                self.assertEqual(app_ov["health"]["promotionPrNumbers"], [3, 7])
                self.assertTrue(app_ov["health"]["promotionPending"])
                pr_rows = {p["number"]: p for p in app_ov["deployment"]["openPrs"]}
                self.assertTrue(pr_rows[3]["onStaging"] and pr_rows[3]["approved"])
                self.assertTrue(pr_rows[4]["onStaging"] and not pr_rows[4]["approved"])
                self.assertTrue(pr_rows[7]["onStaging"] and pr_rows[7]["approved"])

                # Public /api/health exposes non-sensitive subset PR numbers without PII
                st_h, h_raw, _ = self._invoke("GET", "/api/health")
                self.assertEqual(st_h, 200)
                h_data = json.loads(h_raw)
                self.assertEqual(h_data["environment"], "production")
                self.assertTrue(h_data["promotionPending"])
                self.assertEqual(h_data["promotionRevision"], "great-minds-staging-00004-multi")
                self.assertEqual(h_data["promotionPrNumbers"], [3, 7])
                self.assertEqual(h_data["promotionPrNumber"], "3")
                self.assertNotIn("approvedBy", h_data)

                # Hold (unapprove) PR #3 -> only PR #7 remains queued
                st_hold, hold_raw, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "unapprove_pr", "prNumber": 3},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(st_hold, 200)
                hold_ov = json.loads(hold_raw)
                self.assertTrue(hold_ov["health"]["promotionPending"])
                self.assertEqual(hold_ov["health"]["promotionPrNumbers"], [7])

                # Cancel clears the entire pending queue
                st_can, can_raw, _ = self._invoke(
                    "POST",
                    "/api/analytics/promotion",
                    body={"action": "cancel"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                self.assertEqual(st_can, 200)
                can_ov = json.loads(can_raw)
                self.assertEqual(can_ov["deployment"]["promotion"]["status"], "idle")
                self.assertFalse(can_ov["health"]["promotionPending"])
                self.assertEqual(can_ov["health"]["promotionPrNumbers"], [])
        finally:
            app_mod.rooms.pop(code, None)

    def test_merged_pr_moves_to_done_list_and_cannot_be_approved(self):
        st_login, login_raw, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"code": "CHAI-ADMIN-TEST-99"},
        )
        self.assertEqual(st_login, 200)
        token = json.loads(login_raw)["token"]

        open_stub = {"pullRequests": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}
        merged_stub = {
            "pullRequests": [
                {
                    "number": 3,
                    "title": "Fix #1: Switch between dark and light mode",
                    "summary": "Adds light and dark mode toggle",
                    "branch": "fix/issue-1",
                    "sha": "88cfdc9af9bc6904929dff539c0b4734094d88c1",
                    "url": "https://github.com/sivaedupuganti/chilling-with-chai/pull/3",
                    "mergedAt": "2026-12-26T03:20:00Z",
                    "updatedAt": "2026-12-26T03:20:00Z",
                    "labels": [],
                }
            ],
            "githubOk": True,
            "repo": "sivaedupuganti/chilling-with-chai",
        }

        closed_issues_stub = {
            "issues": [
                {
                    "id": "gh-1",
                    "number": 1,
                    "title": "Switch between dark and light mode",
                    "summary": "Dark mode request",
                    "kind": "feature",
                    "labels": ["enhancement"],
                    "priority": "",
                    "isPrioritized": False,
                    "game": "",
                    "votes": 3,
                    "comments": 1,
                    "state": "closed",
                    "url": "https://github.com/sivaedupuganti/chilling-with-chai/issues/1",
                    "createdAt": "2026-12-20T01:00:00Z",
                    "updatedAt": "2026-12-26T03:20:00Z",
                    "closedAt": "2026-12-26T03:20:00Z",
                    "source": "github",
                }
            ],
            "githubOk": True,
            "repo": "sivaedupuganti/chilling-with-chai",
        }
        # Seed a stale promotion approval for PR #3 to verify it gets filtered out once PR #3 is merged
        self.test_store.approve_pr_for_promotion(
            "great-minds-staging-00005-qfj",
            3,
            ADMIN_EMAIL,
            branch="fix/issue-1",
            title="Fix #1",
        )
        fake_staging_health = {
            "status": "ok",
            "environment": "staging",
            "revision": "great-minds-staging-00005-qfj",
            "gitRef": "fix/issue-1",
            "gitSha": "a855acf5f06b9d8bddd0d6cb78fb113892d0f7df",
            "stagedPrNumbers": [3],
        }
        with mock.patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "K_REVISION": "great-minds-00099-prod",
            },
            clear=False,
        ), mock.patch.object(
            app_mod, "fetch_staging_health", return_value=fake_staging_health
        ), mock.patch.object(
            app_mod.feedback_service, "list_open_pull_requests", return_value=open_stub
        ), mock.patch.object(
            app_mod.feedback_service, "list_merged_pull_requests", return_value=merged_stub
        ), mock.patch.object(
            app_mod.feedback_service, "list_closed_issues", return_value=closed_issues_stub
        ):
            st_ov, ov_raw, _ = self._invoke(
                "GET",
                "/api/analytics/overview?days=30",
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_ov, 200)
            ov = json.loads(ov_raw)
            self.assertEqual(ov["deployment"]["openPrs"], [])
            # Already-merged PR #3 must NOT appear as staged or queued for publish
            self.assertEqual(ov["deployment"]["stagedPrNumbers"], [])
            self.assertTrue(ov["deployment"]["stagingSynced"])
            self.assertFalse(ov["health"]["promotionPending"])
            self.assertEqual(ov["health"]["promotionPrNumbers"], [])
            self.assertEqual(len(ov["deployment"]["mergedPrs"]), 1)
            self.assertEqual(ov["deployment"]["mergedPrs"][0]["number"], 3)
            self.assertEqual(ov["deployment"]["mergedPrs"][0]["mergedAt"], "2026-12-26T03:20:00Z")
            self.assertEqual(len(ov["feedback"]["closedIssues"]), 1)
            self.assertEqual(ov["feedback"]["closedIssues"][0]["number"], 1)

            st_app, app_raw, _ = self._invoke(
                "POST",
                "/api/analytics/promotion",
                body={"action": "approve_pr", "prNumber": 3},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_app, 400)
            self.assertIn("already merged", json.loads(app_raw)["error"].lower())

    def test_admin_issue_priority_labeling_endpoint(self):
        st_login, login_raw, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"code": "CHAI-ADMIN-TEST-99"},
        )
        self.assertEqual(st_login, 200)
        token = json.loads(login_raw)["token"]

        # Unauthenticated request must be rejected
        st_unauth, _, _ = self._invoke(
            "POST",
            "/api/analytics/issue-priority",
            body={"issueNumber": 12, "priority": "P1"},
        )
        self.assertEqual(st_unauth, 401)

        # Invalid priority label must be rejected
        st_bad, _, _ = self._invoke(
            "POST",
            "/api/analytics/issue-priority",
            body={"issueNumber": 12, "priority": "super-high"},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(st_bad, 400)

        # Valid priority update calls GitHub API and preserves non-priority labels
        calls = []

        def fake_gh(method, path, payload=None, require_token=False, timeout=7.0):
            calls.append((method, path, payload))
            if method == "GET" and path.endswith("/issues/12"):
                return 200, {"number": 12, "labels": [{"name": "bug"}, {"name": "P0"}]}
            if method == "POST" and path.endswith("/labels"):
                return 422, {"message": "Validation Failed"}
            if method == "PATCH" and path.endswith("/issues/12"):
                return 200, {"number": 12, "labels": [{"name": n} for n in (payload or {}).get("labels", [])]}
            return 200, []

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_test_token"}, clear=False), mock.patch.object(
            app_mod.feedback_service, "_github_request", side_effect=fake_gh
        ):
            st_ok, ok_raw, _ = self._invoke(
                "POST",
                "/api/analytics/issue-priority",
                body={"issueNumber": 12, "priority": "P1"},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_ok, 200)
            ov = json.loads(ok_raw)
            self.assertIn("feedback", ov)
            patch_calls = [c for c in calls if c[0] == "PATCH"]
            self.assertEqual(len(patch_calls), 1)
            self.assertEqual(patch_calls[0][2]["labels"], ["bug", "P1"])

            # Clearing priority removes P0/P1/prioritized while keeping bug
            calls.clear()
            st_clr, _, _ = self._invoke(
                "POST",
                "/api/analytics/issue-priority",
                body={"issueNumber": 12, "priority": ""},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_clr, 200)
            patch_calls = [c for c in calls if c[0] == "PATCH"]
            self.assertEqual(patch_calls[0][2]["labels"], ["bug"])

    def test_strict_owner_only_access_blocks_other_users_and_bypass(self):
        from server.auth import create_session_token

        # 1. localDev bypass must never be allowed
        st_dev, _, _ = self._invoke("POST", "/api/analytics/login", body={"localDev": True})
        self.assertEqual(st_dev, 400)

        # 2. Another user — even with role='admin' in store — must be rejected (401)
        other_admin = self.test_store.upsert_user("someoneelse@example.com", "Other Admin", "admin")
        other_tok = create_session_token(other_admin)
        st_other, _, _ = self._invoke(
            "GET",
            "/api/analytics/overview",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        self.assertEqual(st_other, 401)

        # 3. When GOOGLE_CLIENT_ID is configured (production), passcode login is blocked
        #    and ONLY verified Google Sign-In as ADMIN_EMAIL is accepted
        orig_verify = app_mod.verify_google_id_token
        try:
            app_mod.GOOGLE_CLIENT_ID = "test-google-client.apps.googleusercontent.com"

            st_cfg, cfg_raw, _ = self._invoke("GET", "/api/analytics/config")
            self.assertEqual(st_cfg, 200)
            cfg = json.loads(cfg_raw)
            self.assertTrue(cfg["googleEnabled"])
            self.assertFalse(cfg["passcodeEnabled"])
            self.assertNotIn("localDevOpen", cfg)

            # Passcode rejected on production when Google OAuth is active
            st_code, _, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
            self.assertEqual(st_code, 403)

            # On Staging (APP_ENV=staging), all admin & analytics endpoints are disabled (404)
            with mock.patch.dict(os.environ, {"APP_ENV": "staging"}, clear=False):
                st_scfg, scfg_raw, _ = self._invoke("GET", "/api/analytics/config")
                self.assertEqual(st_scfg, 404)
                self.assertIn("Production", json.loads(scfg_raw)["error"])

                st_spass, _, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
                self.assertEqual(st_spass, 404)

            # Non-owner Google account rejected with 403
            app_mod.verify_google_id_token = lambda tok: {
                "email": "friend@gmail.com",
                "name": "Friend",
                "picture": "",
            }
            st_friend, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "fake-friend-tok"})
            self.assertEqual(st_friend, 403)

            # Owner Google account (ADMIN_EMAIL) succeeds with 200
            app_mod.verify_google_id_token = lambda tok: {
                "email": ADMIN_EMAIL,
                "name": "Siva",
                "picture": "",
            }
            st_owner, owner_raw, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "fake-owner-tok"})
            self.assertEqual(st_owner, 200)
            owner_tok = json.loads(owner_raw)["token"]
            st_ov, _, _ = self._invoke(
                "GET",
                "/api/analytics/overview",
                headers={"Authorization": f"Bearer {owner_tok}"},
            )
            self.assertEqual(st_ov, 200)
        finally:
            app_mod.verify_google_id_token = orig_verify

    def test_production_unified_releases_reads_staging_health_and_staging_admin_redirects(self):
        # 1. On Staging, GET /admin and /analytics redirect to Production /admin#releases,
        #    all /api/analytics/* endpoints return 404, /api/server-info reports isStaging=True,
        #    and /api/health remains available for Production's release manager.
        with mock.patch.dict(os.environ, {"APP_ENV": "staging"}, clear=False):
            for admin_path in ("/admin", "/analytics"):
                st_red, _, hdrs_red = self._invoke("GET", admin_path)
                self.assertEqual(st_red, 302)
                self.assertEqual(hdrs_red.get("Location"), f"{app_mod.PRODUCTION_URL}/admin#releases")
                self.assertEqual(hdrs_red.get("Content-Length"), "0")

            for get_ep in ("/api/analytics/config", "/api/analytics/overview"):
                st_get, _, _ = self._invoke("GET", get_ep)
                self.assertEqual(st_get, 404)

            for post_ep in (
                "/api/analytics/login",
                "/api/analytics/logout",
                "/api/analytics/promotion",
                "/api/analytics/issue-priority",
                "/api/analytics/refresh-ranking",
            ):
                st_post, _, _ = self._invoke("POST", post_ep, body={})
                self.assertEqual(st_post, 404)

            st_info, info_raw, _ = self._invoke("GET", "/api/server-info")
            self.assertEqual(st_info, 200)
            self.assertTrue(json.loads(info_raw)["isStaging"])

            st_health, health_raw, _ = self._invoke("GET", "/api/health")
            self.assertEqual(st_health, 200)
            self.assertEqual(json.loads(health_raw)["environment"], "staging")

        # 2. On Production, /api/analytics/overview reads live stagedPrNumbers from Staging /api/health
        st_ok, ok_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        self.assertEqual(st_ok, 200)
        token = json.loads(ok_raw)["token"]

        fake_staging_health = {
            "status": "ok",
            "environment": "staging",
            "revision": "great-minds-staging-00008-cj9",
            "gitRef": "fix/issue-2",
            "gitSha": "2affec6471887d85065b9dc6405d1f7a315d2fc0",
            "stagedPrNumbers": [4],
        }
        fake_open_prs = {
            "githubOk": True,
            "repo": "sivaedupuganti/chilling-with-chai",
            "pullRequests": [
                {"number": 4, "title": "Fix #2: Leave room visibility", "branch": "fix/issue-2", "sha": "2affec6", "draft": True},
                {"number": 5, "title": "Unstaged WIP PR", "branch": "fix/issue-9", "sha": "deadbee", "draft": True},
            ],
        }
        fake_merged = {"githubOk": True, "repo": "sivaedupuganti/chilling-with-chai", "pullRequests": []}

        with mock.patch.dict(os.environ, {"APP_ENV": "production", "K_REVISION": "great-minds-00010-abc"}, clear=False), \
             mock.patch.object(app_mod, "fetch_staging_health", return_value=fake_staging_health), \
             mock.patch.object(app_mod.feedback_service, "list_open_pull_requests", return_value=fake_open_prs), \
             mock.patch.object(app_mod.feedback_service, "list_merged_pull_requests", return_value=fake_merged), \
             mock.patch.object(app_mod.feedback_service, "list_closed_issues", return_value={"issues": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}):
            st_ov, ov_raw, _ = self._invoke(
                "GET",
                "/api/analytics/overview",
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_ov, 200)
            ov = json.loads(ov_raw)
            dep = ov["deployment"]
            self.assertEqual(dep["stagedPrNumbers"], [4])
            self.assertEqual(dep["stagingRevision"], "great-minds-staging-00008-cj9")
            pr4 = next(p for p in dep["openPrs"] if p["number"] == 4)
            pr5 = next(p for p in dep["openPrs"] if p["number"] == 5)
            self.assertTrue(pr4["onStaging"])
            self.assertFalse(pr5["onStaging"])

            # Approving unstaged PR #5 on Production is blocked (400)
            st_bad, _, _ = self._invoke(
                "POST",
                "/api/analytics/promotion",
                body={"action": "approve_pr", "prNumber": 5},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_bad, 400)

            # Approving staged PR #4 directly from Production succeeds and updates Production /api/health
            st_app, app_raw, _ = self._invoke(
                "POST",
                "/api/analytics/promotion",
                body={"action": "approve_pr", "prNumber": 4, "branch": "fix/issue-2", "title": "Fix #2"},
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_app, 200)
            app_ov = json.loads(app_raw)
            self.assertTrue(app_ov["health"]["promotionPending"])
            self.assertEqual(app_ov["health"]["promotionPrNumbers"], [4])
            self.assertEqual(app_ov["health"]["promotionRevision"], "great-minds-staging-00008-cj9")

    def test_reject_pr_closes_pr_comments_requeues_linked_issue_and_clears_approval(self):
        st_ok, ok_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        self.assertEqual(st_ok, 200)
        token = json.loads(ok_raw)["token"]

        # Pre-approve PR #23 so we also verify rejection removes it from the 6 PM queue
        app_mod.store.approve_pr_for_promotion(
            "great-minds-staging-00010-xyz",
            23,
            ADMIN_EMAIL,
            branch="fix/issue-13",
            title="Fix #13: Host ergonomics",
        )

        # Missing/too-short feedback returns 400
        st_short, short_raw, _ = self._invoke(
            "POST",
            "/api/analytics/promotion",
            body={"action": "reject_pr", "prNumber": 23, "feedback": "no"},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(st_short, 400)
        self.assertIn("description", json.loads(short_raw).get("error", "").lower())

        gh_calls = []

        def fake_gh_req(method, path, payload=None, require_token=False, timeout=6.0):
            gh_calls.append((method, path, payload))
            if method == "GET" and path.endswith("/pulls/23"):
                return 200, {
                    "number": 23,
                    "title": "Fix #13: Host ergonomics",
                    "body": "Fixes #13\n\nAdds host shortcut.",
                    "html_url": "https://github.com/sivaedupuganti/chilling-with-chai/pull/23",
                    "merged": False,
                    "head": {"ref": "fix/issue-13"},
                }
            if method == "GET" and path.endswith("/issues/13"):
                return 200, {
                    "number": 13,
                    "state": "open",
                    "html_url": "https://github.com/sivaedupuganti/chilling-with-chai/issues/13",
                    "labels": [{"name": "enhancement"}, {"name": "P1"}],
                }
            if method == "POST" and path.endswith("/labels"):
                return 422, {"message": "already_exists"}
            if method == "PATCH" and path.endswith("/issues/13"):
                return 200, {"number": 13, "state": "open", "labels": payload.get("labels", [])}
            if method == "POST" and path.endswith("/issues/13/comments"):
                return 201, {"id": 101}
            if method == "POST" and path.endswith("/issues/23/comments"):
                return 201, {"id": 102}
            if method == "PATCH" and path.endswith("/pulls/23"):
                return 200, {"number": 23, "state": "closed"}
            if method == "DELETE" and path.endswith("/git/refs/heads/fix/issue-13"):
                return 204, {}
            return 200, []

        with mock.patch.dict(os.environ, {"APP_ENV": "production", "GITHUB_TOKEN": "ghp_test_token"}, clear=False), \
             mock.patch.object(app_mod.feedback_service, "_github_request", side_effect=fake_gh_req), \
             mock.patch.object(app_mod, "fetch_staging_health", return_value={"status": "ok", "stagedPrNumbers": []}), \
             mock.patch.object(app_mod.feedback_service, "list_open_pull_requests", return_value={"pullRequests": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}), \
             mock.patch.object(app_mod.feedback_service, "list_merged_pull_requests", return_value={"pullRequests": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}), \
             mock.patch.object(app_mod.feedback_service, "list_closed_issues", return_value={"issues": [], "githubOk": True, "repo": "sivaedupuganti/chilling-with-chai"}), \
             mock.patch.object(app_mod.feedback_service, "list_open_issues", return_value={"issues": [], "total": 0, "githubConfigured": True, "repoIssuesUrl": "https://github.com/sivaedupuganti/chilling-with-chai/issues"}):
            st_rej, rej_raw, _ = self._invoke(
                "POST",
                "/api/analytics/promotion",
                body={
                    "action": "reject_pr",
                    "prNumber": 23,
                    "issueNumber": 13,
                    "feedback": "Button still overlaps on mobile Safari; please move it below the lobby header.",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(st_rej, 200, rej_raw)
            data = json.loads(rej_raw)
            rej = data["rejection"]
            self.assertTrue(rej["ok"])
            self.assertEqual(rej["prNumber"], 23)
            self.assertEqual(rej["issueNumber"], 13)
            self.assertFalse(rej["createdIssue"])
            self.assertTrue(rej["closed"])
            self.assertTrue(rej["branchDeleted"])

            # Verify PR #23 was removed from the 6 PM publish approval queue
            self.assertFalse(data["health"]["promotionPending"])
            self.assertEqual(data["health"]["promotionPrNumbers"], [])

            # Verify linked issue #13 kept P1 priority + got needs-rework label + admin feedback comment
            issue_patch = next(c for c in gh_calls if c[0] == "PATCH" and c[1].endswith("/issues/13"))
            self.assertEqual(issue_patch[2]["state"], "open")
            self.assertIn("P1", issue_patch[2]["labels"])
            self.assertIn("needs-rework", issue_patch[2]["labels"])

            issue_comment = next(c for c in gh_calls if c[0] == "POST" and c[1].endswith("/issues/13/comments"))
            self.assertIn("mobile Safari", issue_comment[2]["body"])

            pr_close = next(c for c in gh_calls if c[0] == "PATCH" and c[1].endswith("/pulls/23"))
            self.assertEqual(pr_close[2]["state"], "closed")

            branch_del = next(c for c in gh_calls if c[0] == "DELETE" and c[1].endswith("/git/refs/heads/fix/issue-13"))
            self.assertIsNotNone(branch_del)

    def test_reject_direct_pr_without_linked_issue_creates_prioritized_rework_issue(self):
        gh_calls = []

        def fake_gh_req(method, path, payload=None, require_token=False, timeout=6.0):
            gh_calls.append((method, path, payload))
            if method == "GET" and path.endswith("/pulls/40"):
                return 200, {
                    "number": 40,
                    "title": "Tweak lobby animations",
                    "body": "Small animation adjustment.",
                    "html_url": "https://github.com/sivaedupuganti/chilling-with-chai/pull/40",
                    "merged": False,
                    "head": {"ref": "feature/lobby-anim"},
                }
            if method == "POST" and path.endswith("/labels"):
                return 201, {}
            if method == "POST" and path.endswith("/issues"):
                return 201, {
                    "number": 99,
                    "html_url": "https://github.com/sivaedupuganti/chilling-with-chai/issues/99",
                }
            if method == "POST" and path.endswith("/issues/40/comments"):
                return 201, {"id": 201}
            if method == "PATCH" and path.endswith("/pulls/40"):
                return 200, {"number": 40, "state": "closed"}
            return 200, {}

        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_test_token"}, clear=False), \
             mock.patch.object(app_mod.feedback_service, "_github_request", side_effect=fake_gh_req):
            code, res = app_mod.feedback_service.reject_pull_request(
                40,
                "Animation flickers when dark mode is enabled.",
                admin_email=ADMIN_EMAIL,
            )
            self.assertEqual(code, 200, res)
            self.assertTrue(res["createdIssue"])
            self.assertEqual(res["issueNumber"], 99)
            self.assertFalse(res["branchDeleted"])  # non-fix/ branch is left untouched

            issue_create = next(c for c in gh_calls if c[0] == "POST" and c[1].endswith("/issues"))
            self.assertIn("prioritized", issue_create[2]["labels"])
            self.assertIn("needs-rework", issue_create[2]["labels"])
            self.assertIn("dark mode", issue_create[2]["body"])


if __name__ == "__main__":
    unittest.main()
