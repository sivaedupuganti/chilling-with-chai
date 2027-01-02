"""Unit tests for the Admin Analytics view & endpoints (/admin, /api/analytics/*)."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import server.app as app_mod
from server.store import ADMIN_EMAIL, ArcadeStore


class TestAdminAnalytics(unittest.TestCase):
    def setUp(self):
        # A developer's own GitHub login must not be used: marking a PR changes labels on GitHub.
        no_login = mock.patch.dict(os.environ, {"GITHUB_TOKEN": "", "GH_TOKEN": ""})
        no_login.start()
        self.addCleanup(no_login.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.test_store = ArcadeStore(Path(self._tmp.name) / "arcade.json")
        self._orig_store = app_mod.store
        self._orig_invite = app_mod.ADMIN_INVITE_CODE
        self._orig_google_id = app_mod.GOOGLE_CLIENT_ID
        self._orig_limiter = app_mod.rate_limiter
        app_mod.store = self.test_store
        app_mod.rate_limiter = type(self._orig_limiter)()
        app_mod.ADMIN_INVITE_CODE = "CHAI-ADMIN-TEST-99"
        app_mod.GOOGLE_CLIENT_ID = ""

    def tearDown(self):
        app_mod.store = self._orig_store
        app_mod.rate_limiter = self._orig_limiter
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

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_sign_out_is_available_during_overview_failure_and_can_be_retried(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");
            const flush = () => new Promise(setImmediate);
            const response = (status, data) => ({ ok: status < 400, status, json: async () => data });

            async function checkTab(tab, heading, failLogout) {
              const container = {};
              const button = {
                addEventListener: (_, listener) => { button.click = listener; },
                focus: () => {},
              };
              const reloads = [];
              const attempts = [];
              let rejectOverview;
              const context = vm.createContext({
                window: { location: { reload: () => reloads.push(true) } },
                document: {
                  getElementById: (id) => {
                    if (id === "admin-analytics-root") return container;
                    if (id === "btn-admin-logout" && container.innerHTML?.includes(id)) return button;
                    return null;
                  },
                  querySelectorAll: () => [],
                },
                setInterval: () => 1,
                clearInterval: () => {},
                fetch: async (url, options) => {
                  if (url === "/api/analytics/config") return response(200, { authenticated: true });
                  if (url.startsWith("/api/analytics/overview?")) {
                    return new Promise((_, reject) => { rejectOverview = reject; });
                  }
                  assert.equal(url, "/api/analytics/logout");
                  assert.equal(options.method, "POST");
                  assert.equal(options.credentials, "same-origin");
                  attempts.push(true);
                  if (attempts.length === 1) return failLogout();
                  return response(200, { ok: true });
                },
              });
              vm.runInContext(source, context);
              const admin = context.window.ChaiAdmin;
              admin.setActiveTab(tab, { silent: true });
              admin.mountFullView();
              await flush();
              assert.ok(container.innerHTML.includes(heading));
              assert.match(container.innerHTML, /Loading analytics/);
              assert.match(container.innerHTML, /id="btn-admin-logout"/);

              rejectOverview(new Error("unavailable"));
              await flush();
              assert.match(container.innerHTML, /Failed to load analytics/);
              const signingOut = button.click();
              assert.match(container.innerHTML, /Signing Out/);
              await signingOut;
              assert.match(container.innerHTML, /Could not sign out/);
              assert.match(container.innerHTML, /id="btn-admin-logout"[^>]+>\s*Sign Out/);
              assert.equal(reloads.length, 0);

              await button.click();
              assert.equal(reloads.length, 1);
              assert.equal(attempts.length, 2);
            }

            (async () => {
              await checkTab("analytics", "Arcade Analytics", () => response(503, {}));
              await checkTab("releases", "Issues &amp; Releases", () => { throw Error("offline"); });
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_staging_card_asks_for_an_approval_only_while_a_release_waits_for_one(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const vm = require("node:vm");
            const source = require("node:fs").readFileSync(process.argv[1], "utf8");
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            async function link(...states) {
              const container = {};
              const pr = (state, i) => ({
                number: i + 1, title: "Change", url: "pr", live: false, onStaging: true, release: { state, url: `run-${state}` },
              });
              const overview = {
                deployment: { stagingGitSha: "b".repeat(40), stagingReachable: true, approvalUrl: "all-runs", mergedPrs: states.map(pr) },
                health: { gitSha: "a".repeat(40) },
              };
              const context = vm.createContext({
                window: { location: {} },
                document: { getElementById: (id) => (id === "admin-analytics-root" ? container : null), querySelectorAll: () => [] },
                setInterval: () => 1,
                clearInterval: () => {},
                fetch: async (url) => response(url === "/api/analytics/config" ? { authenticated: true } : overview),
              });
              vm.runInContext(source, context);
              context.window.ChaiAdmin.setActiveTab("releases", { silent: true });
              context.window.ChaiAdmin.mountFullView();
              for (let i = 0; i < 5; i++) await new Promise(setImmediate);
              const actions = container.innerHTML.split("admin-env-sub-actions")[1].split("admin-env-arrow")[0];
              const [, href, text] = actions.match(/<a [^>]*href="([^"]*)"[^>]*>([^<]*)</);
              return `${text} ${href}`;
            }

            (async () => {
              assert.equal(await link("ready"), "Approve on GitHub ↗ run-ready");
              assert.equal(await link("testing", "ready"), "Approve on GitHub ↗ run-ready");
              assert.equal(await link("publishing"), "Publish is running ↗ run-publishing");
              assert.equal(await link("testing"), "Testing on Staging ↗ run-testing");
              assert.equal(await link("not-released"), "Not released ↗ run-not-released");
              assert.equal(await link(""), "See releases on GitHub ↗ all-runs");
              assert.equal(await link(), "See releases on GitHub ↗ all-runs");
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_release_says_its_state_once_and_links_its_report(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const vm = require("node:vm");
            const source = require("node:fs").readFileSync(process.argv[1], "utf8");
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            async function page(state, deployment = {}) {
              const container = {};
              const pr = (number) => ({
                number, title: "Change", url: "pr", live: false, onStaging: true, linkedIssueNumbers: [number + 10],
                release: { state, url: "release-run" },
              });
              const overview = {
                deployment: {
                  stagingGitSha: "b".repeat(40), stagingReachable: true, approvalUrl: "all-runs",
                  stagingReportUrl: "https://reports.example/page", mergedPrs: [pr(1), pr(2), pr(3)], ...deployment,
                },
                health: { gitSha: "a".repeat(40) },
              };
              const context = vm.createContext({
                window: { location: {} },
                document: { getElementById: (id) => (id === "admin-analytics-root" ? container : null), querySelectorAll: () => [] },
                setInterval: () => 1,
                clearInterval: () => {},
                fetch: async (url) => response(url === "/api/analytics/config" ? { authenticated: true } : overview),
              });
              vm.runInContext(source, context);
              context.window.ChaiAdmin.setActiveTab("releases", { silent: true });
              context.window.ChaiAdmin.mountFullView();
              for (let i = 0; i < 5; i++) await new Promise(setImmediate);
              return container.innerHTML;
            }
            const count = (html, text) => html.split(text).length - 1;
            const report = 'href="https://reports.example/page"';

            (async () => {
              const checked = { stagingChecks: {
                11: { result: "pass", url: "comment", text: "- **pass**: `bed` scores\n<img src=x>" },
                12: { result: "fail", url: "comment", text: "Hidden button." },
              } };
              const ready = await page("ready", checked);
              assert.equal(count(ready, "Ready to approve"), 1);
              assert.equal(count(ready, "Approve on GitHub"), 1);
              assert.equal(count(ready, 'href="release-run"'), 1);
              assert.equal(count(ready, ">On Staging<"), 3);
              assert.equal(count(ready, report), 1);
              assert.ok(ready.includes("<strong>Staging report</strong>: 1 fail, 1 pass, 1 no result yet</summary>"));
              assert.ok(ready.includes('<p class="is-item"><strong>pass</strong>: <code>bed</code> scores</p><p class="">&lt;img src=x&gt;</p>'));
              assert.ok(ready.includes("Hidden button."));

              const publishing = await page("publishing", checked);
              assert.equal(count(publishing, "Publish is running"), 1);
              assert.equal(count(publishing, "Ready to approve"), 0);

              // The page still shows the previous version until the tester has posted a result for this one.
              const untested = await page("testing");
              assert.equal(count(untested, report), 0);
              assert.equal(count(untested, "Staging report is not ready yet"), 1);

              const unset = await page("ready", { ...checked, stagingReportUrl: "" });
              assert.ok(unset.includes("Add the link to the screens") && unset.includes("Hidden button."));

              const nonApp = await page("ready", {
                stagingEvidenceUrl: "/admin/evidence/" + "b".repeat(40),
                stagingReportUrl: "",
                stagingChecks: {
                  11: { result: "no app changes", url: "comment", text: "- **no app changes**: Only workflow files changed." },
                },
              });
              assert.ok(nonApp.includes("<strong>Staging report</strong>: 1 no app changes, 2 no result yet</summary>"));
              assert.ok(nonApp.includes('class="admin-meta-chip admin-release-state is-check-no-app-changes"'));
              assert.ok(nonApp.includes("#11 no app changes ↗"));
              assert.ok(!nonApp.includes("Add the link to the screens"));

              // The approval can still be found when Staging does not answer.
              const pr = { number: 1, title: "Change", url: "pr", live: false, onStaging: false, release: { state: "ready", url: "release-run" } };
              const unreachable = await page("ready", { stagingGitSha: "", stagingReachable: false, mergedPrs: [pr] });
              assert.equal(count(unreachable, "Approve on GitHub"), 1);
              assert.equal(count(unreachable, "Staging report is not ready yet"), 0);
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_staging_card_shows_the_release_button_above_the_queued_prs(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const vm = require("node:vm");
            const source = require("node:fs").readFileSync(process.argv[1], "utf8");
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            async function stagingCard(state) {
              const container = {};
              const overview = {
                deployment: {
                  stagingGitSha: "b".repeat(40), stagingReachable: true, approvalUrl: "all-runs", updateUrl: "update-run",
                  mergedPrs: [
                    { number: 1, title: "Staged", url: "pr", live: false, onStaging: true, release: { state, url: "release-run" } },
                    { number: 2, title: "Waits", url: "pr", live: false, onStaging: false, release: { state: "queued", url: "" } },
                  ],
                },
                health: { gitSha: "a".repeat(40) },
              };
              const context = vm.createContext({
                window: { location: {} },
                document: { getElementById: (id) => (id === "admin-analytics-root" ? container : null), querySelectorAll: () => [] },
                setInterval: () => 1,
                clearInterval: () => {},
                fetch: async (url) => response(url === "/api/analytics/config" ? { authenticated: true } : overview),
              });
              vm.runInContext(source, context);
              context.window.ChaiAdmin.setActiveTab("releases", { silent: true });
              context.window.ChaiAdmin.mountFullView();
              for (let i = 0; i < 5; i++) await new Promise(setImmediate);
              return container.innerHTML.split("admin-env-strip")[1].split("admin-env-arrow")[0];
            }

            const inOrder = (html, ...parts) => {
              const found = parts.map((part) => html.indexOf(part));
              assert.ok(found.every((at, i) => at >= 0 && (i === 0 || at > found[i - 1])), `${parts} at ${found}`);
            };

            (async () => {
              const publishing = await stagingCard("publishing");
              inOrder(publishing, "PR #1", "Version details", "btn btn-ghost btn-xs", "Queued for the next release", "PR #2");
              assert.ok(!publishing.split("Queued for the next release")[1].includes("Publish is running"));
              assert.ok(!publishing.includes("Update release"));

              // "Update release" takes the queued PRs along, so it stays below them.
              const ready = await stagingCard("ready");
              inOrder(ready, "PR #1", "Approve on GitHub", "Queued for the next release", "PR #2", "Update release");
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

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
            self.assertTrue(ov["deployment"]["approvalUrl"].endswith("/actions/workflows/publish.yml"))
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

        finally:
            app_mod.rooms.pop(code, None)

    def test_merged_pr_moves_to_done_list(self):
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
        fake_staging_health = {
            "status": "ok",
            "environment": "staging",
            "revision": "great-minds-staging-00005-qfj",
            "gitRef": "fix/issue-1",
            "gitSha": "a855acf5f06b9d8bddd0d6cb78fb113892d0f7df",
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
            app_mod.feedback_service, "list_release_runs", return_value=[]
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
            self.assertEqual(len(ov["deployment"]["mergedPrs"]), 1)
            self.assertEqual(ov["deployment"]["mergedPrs"][0]["number"], 3)
            self.assertEqual(ov["deployment"]["mergedPrs"][0]["mergedAt"], "2026-12-26T03:20:00Z")
            self.assertTrue(ov["deployment"]["mergedPrs"][0]["live"])
            self.assertEqual(len(ov["feedback"]["closedIssues"]), 1)
            self.assertEqual(ov["feedback"]["closedIssues"][0]["number"], 1)


    MERGED = [
        {"number": 9, "sha": "c" * 40, "mergedAt": "2026-12-27T07:58:35Z"},
        {"number": 8, "sha": "b" * 40, "mergedAt": "2026-12-27T07:39:50Z"},
        {"number": 7, "sha": "a" * 40, "mergedAt": "2026-12-27T06:37:35Z"},
    ]

    def test_merged_work_is_done_only_once_it_is_live(self):
        def live(sha):
            return [pr["number"] for pr in app_mod.with_release_state(self.MERGED, sha, "", []) if pr["live"]]

        self.assertEqual(live("c" * 40), [9, 8, 7])
        self.assertEqual(live("b" * 40), [8, 7])
        self.assertEqual(live("a" * 7), [7])  # after going back to an older version
        self.assertEqual(live("d" * 40), [9, 8, 7])
        self.assertEqual(live(""), [9, 8, 7])
        self.assertNotIn("live", self.MERGED[0])  # the list is shared with the cache

    def test_staging_results_count_only_from_people_with_write_access(self):
        def comment(issue, body, who="COLLABORATOR"):
            return {"issue_url": f"https://api.github.com/repos/o/r/issues/{issue}", "body": body,
                    "author_association": who, "html_url": f"c{issue}"}

        service = app_mod.feedback_service.__class__()
        comments = [
            comment(5, "**Staging check** of version abc1234: pass"),
            comment(6, "**Staging check** of version abc1234: **fail**. The button is hidden.\n\n- **fail**: on a phone\n\n_Team Masala_"),
            comment(7, "**Staging check** of version abc1234: pass", who="NONE"),
            comment(8, "**Staging check** of version 9999999: pass"),
        ]
        with unittest.mock.patch.object(service, "_github_request", return_value=(200, comments)):
            checks = service.list_staging_checks("abc1234" + "0" * 33)
        self.assertEqual({n: c["result"] for n, c in checks.items()}, {"5": "pass", "6": "fail"})
        self.assertEqual([checks[n]["text"] for n in ("5", "6")], ["", "- **fail**: on a phone"])

    def test_staging_report_survives_more_than_100_newer_repo_comments(self):
        _, ok_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        token = json.loads(ok_raw)["token"]

        live_sha, staging_sha = "a" * 40, "b" * 40
        merged_stub = {
            "pullRequests": [
                {
                    "number": 12, "title": "Fix #341", "summary": "", "branch": "fix/issue-341",
                    "sha": staging_sha, "url": "https://example.com/pull/12",
                    "mergedAt": "2026-12-27T08:10:00Z", "updatedAt": "2026-12-27T08:10:00Z",
                    "labels": [], "linkedIssueNumber": 341, "linkedIssueNumbers": [341],
                },
                {
                    "number": 11, "title": "Fix #340", "summary": "", "branch": "fix/issue-340",
                    "sha": "c" * 40, "url": "https://example.com/pull/11",
                    "mergedAt": "2026-12-27T08:05:00Z", "updatedAt": "2026-12-27T08:05:00Z",
                    "labels": [], "linkedIssueNumber": 340, "linkedIssueNumbers": [340],
                },
                {
                    "number": 10, "title": "Fix #339", "summary": "", "branch": "fix/issue-339",
                    "sha": live_sha, "url": "https://example.com/pull/10",
                    "mergedAt": "2026-12-27T07:00:00Z", "updatedAt": "2026-12-27T07:00:00Z",
                    "labels": [], "linkedIssueNumber": 339, "linkedIssueNumbers": [339],
                },
            ],
            "githubOk": True,
            "repo": "sivaedupuganti/chilling-with-chai",
        }
        runs_stub = [
            {"workflow": "stage", "sha": staging_sha, "status": "completed", "conclusion": "success",
             "url": "https://example.com/stage", "createdAt": "2026-12-27T08:11:00Z"},
            {"workflow": "publish", "sha": staging_sha, "status": "waiting", "conclusion": "",
             "url": "https://example.com/publish", "createdAt": "2026-12-27T08:12:00Z"},
        ]

        def comment(issue, body, who="COLLABORATOR", url=""):
            return {
                "issue_url": f"https://api.github.com/repos/sivaedupuganti/chilling-with-chai/issues/{issue}",
                "body": body,
                "author_association": who,
                "html_url": url or f"https://example.com/issues/{issue}#c",
            }

        issue_comments = {
            340: [
                comment(340, f"**Staging check** of version {staging_sha[:7]}: fail\n\n- old fail", url="c340-old"),
                comment(340, f"**Staging check** of version {staging_sha[:7]}: pass\n\n- retested ok\n\n_Team Masala_", url="c340-new"),
            ],
            341: [
                comment(341, f"**Staging check** of version {staging_sha[:7]}: **fail**. Broken.\n\n- **fail**: broken\n\n_Team Masala_", url="c341-fail"),
                comment(341, f"**Staging check** of version {staging_sha[:7]}: pass", who="NONE", url="c341-untrusted"),
            ],
        }
        noise = [comment(999, f"Ordinary comment #{i}") for i in range(120)]

        def fake_http(method, url, headers, payload):
            for num, rows in issue_comments.items():
                if f"/issues/{num}/comments" in url:
                    return 200, rows
            if "/issues/comments" in url:
                # Repo-wide first page has only newer ordinary comments; older checks are not in top 100.
                return 200, noise[:100] if url.endswith("page=1") else noise[100:]
            return 404, {}

        app_mod.feedback_service.invalidate_cache()
        with mock.patch.dict(os.environ, {"APP_ENV": "production"}, clear=False), \
             mock.patch.object(app_mod, "get_deploy_git_info", return_value={"gitSha": live_sha, "gitRef": "main"}), \
             mock.patch.object(app_mod, "fetch_staging_health", return_value={"status": "ok", "gitSha": staging_sha}), \
             mock.patch.object(app_mod.feedback_service, "_http_fn", side_effect=fake_http), \
             mock.patch.object(app_mod.feedback_service, "list_open_pull_requests", return_value={"pullRequests": []}), \
             mock.patch.object(app_mod.feedback_service, "list_merged_pull_requests", return_value=merged_stub), \
             mock.patch.object(app_mod.feedback_service, "list_release_runs", return_value=runs_stub), \
             mock.patch.object(app_mod.feedback_service, "list_closed_issues", return_value={"issues": []}), \
             mock.patch.object(app_mod.feedback_service, "list_open_issues", return_value={"issues": []}):
            st_ov, ov_raw, _ = self._invoke(
                "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {token}"}
            )

        self.assertEqual(st_ov, 200)
        checks = json.loads(ov_raw)["deployment"]["stagingChecks"]
        self.assertEqual({k: v["result"] for k, v in checks.items()}, {"340": "pass", "341": "fail"})
        self.assertEqual(checks["340"]["url"], "c340-new")
        self.assertEqual(checks["340"]["text"], "- retested ok")
        self.assertEqual(checks["341"]["url"], "c341-fail")
        self.assertEqual(checks["341"]["text"], "- **fail**: broken")

    def test_staging_checks_paginate_and_cache_cleanly(self):
        sha = "abc1234" + "0" * 33
        service = app_mod.feedback_service.__class__()
        calls = []

        def comment(issue, body, who="COLLABORATOR", include_issue_url=True):
            row = {
                "body": body,
                "author_association": who,
                "html_url": f"c{issue}",
            }
            if include_issue_url:
                row["issue_url"] = f"https://api.github.com/repos/o/r/issues/{issue}"
            return row

        page1 = [comment(42, f"noise {i}") for i in range(100)]
        page2 = [
            comment(42, f"**Staging check** of version {sha[:7]}: pass\n\n- verified", include_issue_url=False),
            comment(42, "newer note"),
        ]

        def fake_request(method, path, **kwargs):
            calls.append(path)
            if "/issues/42/comments" in path:
                return 200, (page1 if path.endswith("page=1") else page2)
            if "/issues/comments" in path:
                return 200, (page1 if path.endswith("page=1") else [comment(77, f"**Staging check** of version {sha[:7]}: fail")])
            return 404, {}

        with mock.patch.object(service, "_github_request", side_effect=fake_request):
            # Empty issue_numbers makes zero requests.
            self.assertEqual(service.list_staging_checks(sha, issue_numbers=[]), {})
            self.assertEqual(calls, [])

            # Per-issue mode paginates past >100 comments on the same issue.
            checks = service.list_staging_checks(sha, issue_numbers=[42])
            self.assertEqual(checks["42"]["result"], "pass")
            self.assertEqual(checks["42"]["text"], "- verified")
            self.assertEqual(len(calls), 2)

            # Cached within TTL without force_refresh.
            calls.clear()
            cached = service.list_staging_checks(sha, issue_numbers=[42])
            self.assertEqual(cached["42"]["result"], "pass")
            self.assertEqual(calls, [])

            # Changing staging_sha bypasses stale cache and re-fetches.
            other_sha = "def5678" + "0" * 33
            self.assertEqual(service.list_staging_checks(other_sha, issue_numbers=[42]), {})
            self.assertEqual(len(calls), 2)

            # force_refresh re-fetches.
            calls.clear()
            refreshed = service.list_staging_checks(sha, force_refresh=True, issue_numbers=[42])
            self.assertEqual(refreshed["42"]["result"], "pass")
            self.assertEqual(len(calls), 2)

            # Fallback (issue_numbers=None) paginates repo comments past top 100 too.
            calls.clear()
            fallback = service.list_staging_checks(sha)
            self.assertEqual(fallback["77"]["result"], "fail")
            self.assertEqual(len(calls), 2)

    def test_merged_work_says_what_its_release_is_waiting_for(self):
        def run(workflow, letter, status, conclusion="", minute=0):
            return {
                "workflow": workflow, "sha": letter * 40, "status": status, "conclusion": conclusion,
                "url": f"{workflow}-{letter}", "createdAt": f"2026-12-27T09:{minute:02}:00Z",
            }

        def states(*runs, staging="b"):
            prs = app_mod.with_release_state(self.MERGED, "a" * 40, staging * 40, list(runs))
            self.assertEqual([pr["onStaging"] for pr in prs[:2]], [staging == "c", True])
            self.assertNotIn("release", prs[2])  # it is live
            return [pr["release"]["state"] for pr in prs[:2]]

        staged_b, waiting_b = run("stage", "b", "completed", "success", 1), run("publish", "b", "waiting", minute=2)
        self.assertEqual(states(), ["", ""])
        self.assertEqual(states(run("stage", "b", "in_progress")), ["queued", "testing"])
        self.assertEqual(states(staged_b, waiting_b), ["queued", "ready"])
        testing_c = run("stage", "c", "in_progress", minute=3)
        self.assertEqual(states(staged_b, waiting_b, testing_c), ["testing", "ready"])
        self.assertEqual(states(waiting_b, run("stage", "c", "completed", "failure", 3)), ["failed", "ready"])
        replaced_b, waiting_c = run("publish", "b", "completed", "cancelled", 2), run("publish", "c", "waiting", minute=4)
        self.assertEqual(states(staged_b, replaced_b, waiting_c, staging="c"), ["ready", "ready"])
        self.assertEqual(states(staged_b, run("publish", "b", "in_progress", minute=2)), ["queued", "publishing"])
        rejected_b = run("publish", "b", "completed", "failure", 2)
        self.assertEqual(states(staged_b, rejected_b), ["queued", "not-released"])
        # The view pauses exactly when the hourly cut does, also after a failed update on Staging.
        failed_c = run("stage", "c", "completed", "failure", minute=9)
        self.assertTrue(app_mod.release_paused(self.MERGED, [rejected_b, failed_c]))
        self.assertFalse(app_mod.release_paused(self.MERGED, [staged_b, waiting_b]))
        other = lambda staging, *runs: app_mod.waiting_version_not_on_staging(self.MERGED, "a" * 40, staging * 40, list(runs))
        self.assertEqual(other("c", waiting_b, failed_c), "b" * 40)
        self.assertEqual(other("b", waiting_b), "")
        self.assertEqual(other("c", staged_b, failed_c), "")
        self.assertEqual(other("", waiting_b), "")  # Staging does not answer
        self.assertEqual(other("c", run("publish", "a", "waiting")), "")  # going back
        self.assertEqual(other("c", run("publish", "d", "waiting")), "")  # going back past the latest merged PRs
        older_again = [run("publish", "b", "completed", "success"), run("publish", "a", "completed", "success", minute=5)]
        self.assertTrue(app_mod.release_paused(self.MERGED, older_again))
        self.assertEqual(states(staged_b, rejected_b, testing_c), ["testing", "testing"])
        # Live before, then taken back. A request for an even older version changes nothing.
        self.assertEqual(states(run("publish", "b", "completed", "success"), run("publish", "a", "waiting", minute=5)), ["queued", ""])

    def test_release_runs_name_the_version_they_release(self):
        def github(method, url, headers, payload):
            raw = {"head_sha": "c" * 40, "display_title": "Publish " + "b" * 40, "status": "waiting", "conclusion": None}
            return 200, {"workflow_runs": [raw]}

        service = app_mod.feedback_service.__class__(http_fn=github)
        self.assertEqual(
            [(r["workflow"], r["sha"][0], r["status"], r["conclusion"]) for r in service.list_release_runs()],
            [("stage", "c", "waiting", ""), ("publish", "b", "waiting", "")],
        )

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

        # 2. On Production, the admin view shows which version is on Staging
        _, ok_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        token = json.loads(ok_raw)["token"]
        for health, expected in (
            ({"status": "ok", "gitSha": "2affec6471887d85065b9dc6405d1f7a315d2fc0"}, ("2affec6471887d85065b9dc6405d1f7a315d2fc0", True)),
            ({}, ("", False)),
        ):
            with mock.patch.dict(os.environ, {"APP_ENV": "production"}, clear=False), \
                 mock.patch.object(app_mod, "fetch_staging_health", return_value=health):
                st_ov, ov_raw, _ = self._invoke(
                    "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {token}"}
                )
            self.assertEqual(st_ov, 200)
            dep = json.loads(ov_raw)["deployment"]
            self.assertEqual((dep["stagingGitSha"], dep["stagingReachable"]), expected)

    def test_older_rejected_and_done_lists_open_and_close_the_same_way(self):
        js = (Path(app_mod.__file__).parent.parent / "public" / "admin.js").read_text(encoding="utf-8")
        for name in ("older", "rejected", "done"):
            self.assertIn(f"    {name}Expanded: false,", js)
            self.assertIn(f'id="btn-toggle-{name}" class="admin-collapse-trigger" aria-expanded="${{adminState.{name}Expanded}}"', js)
            self.assertIn(f"adminState.{name}Expanded = !adminState.{name}Expanded;", js)

    def test_admin_sets_how_long_a_silent_host_is_kept(self):
        path = "/api/analytics/host-silent"
        with mock.patch.dict(os.environ, {"APP_ENV": "staging"}, clear=False):
            self.assertEqual(self._invoke("POST", path, body={"seconds": 90})[0], 404)
        self.assertEqual(self._invoke("POST", path, body={"seconds": 90})[0], 401)
        login = json.loads(self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})[1])
        self.assertEqual(login["overview"]["hostSilent"], {"seconds": 60, "min": 30, "max": 600, "default": 60})
        headers = {"Authorization": f"Bearer {login['token']}"}
        self.assertEqual(self._invoke("POST", path, body={"seconds": 5}, headers=headers)[0], 400)
        status, raw, _ = self._invoke("POST", path, body={"seconds": 90}, headers=headers)
        self.assertEqual((status, json.loads(raw)["hostSilent"]["seconds"]), (200, 90))

    def test_only_a_signed_in_admin_sets_and_reads_the_staging_report_link(self):
        path, url = "/api/analytics/staging-report", "https://reports.example/page/abc"
        with mock.patch.dict(os.environ, {"APP_ENV": "staging"}, clear=False):
            self.assertEqual(self._invoke("POST", path, body={"url": url})[0], 404)
        self.assertEqual(self._invoke("POST", path, body={"url": url})[0], 401)
        login = json.loads(self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})[1])
        self.assertEqual(login["overview"]["deployment"]["stagingReportUrl"], "")
        headers = {"Authorization": f"Bearer {login['token']}"}
        status, raw, _ = self._invoke("POST", path, body={"url": url}, headers=headers)
        self.assertEqual((status, json.loads(raw)["deployment"]["stagingReportUrl"]), (200, url))
        for wrong in (None, 5, "javascript:alert(1)", "http://reports.example/x", "https://a.example/ x", 'https://a.example/"x', "https://a.example/" + "x" * 300):
            self.assertEqual(self._invoke("POST", path, body={"url": wrong}, headers=headers)[0], 400, wrong)
        for public in ("/api/health", "/api/server-info", "/api/analytics/config", "/api/analytics/overview"):
            self.assertNotIn(url, self._invoke("GET", public)[1])
        status, raw, _ = self._invoke("POST", path, body={"url": ""}, headers=headers)
        self.assertEqual((status, json.loads(raw)["deployment"]["stagingReportUrl"]), (200, ""))

    def test_admin_invite_endpoints_auth_and_revocation(self):
        from server.auth import create_session_token

        # Staging blocks all new endpoints with 404
        with mock.patch.dict(os.environ, {"APP_ENV": "staging"}, clear=False):
            for ep in (
                "/api/analytics/admin-invites",
                "/api/analytics/admin-invites/revoke",
                "/api/analytics/admins/remove",
            ):
                st_s, _, _ = self._invoke("POST", ep, body={})
                self.assertEqual(st_s, 404)

        # Unauthenticated callers blocked (401)
        for ep, payload in (
            ("/api/analytics/admin-invites", {"email": "teammate@example.com"}),
            ("/api/analytics/admin-invites/revoke", {"code": "ABCDEFGHJKLM"}),
            ("/api/analytics/admins/remove", {"email": "teammate@example.com"}),
        ):
            st_u, _, _ = self._invoke("POST", ep, body=payload)
            self.assertEqual(st_u, 401)

        # Login as owner (passcode mode)
        st_login, login_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        self.assertEqual(st_login, 200)
        owner_tok = json.loads(login_raw)["token"]
        owner_hdr = {"Authorization": f"Bearer {owner_tok}"}

        # Initial overview contains owner-only adminAccess
        access = json.loads(login_raw)["overview"]["adminAccess"]
        self.assertEqual(len(access["admins"]), 1)
        self.assertEqual(access["admins"][0]["email"], ADMIN_EMAIL)
        self.assertTrue(access["admins"][0]["isOwner"])
        self.assertEqual(access["pendingInvites"], [])

        # Validation: blank, invalid, owner email
        for bad_email in ("", "not-an-email", ADMIN_EMAIL):
            st_bad, _, _ = self._invoke(
                "POST", "/api/analytics/admin-invites", body={"email": bad_email}, headers=owner_hdr
            )
            self.assertEqual(st_bad, 400)

        # Non-admin editor invite cannot be claimed as admin or revoked via admin-invites/revoke
        editor_inv = self.test_store.create_invite("editor@example.com", ADMIN_EMAIL, role="editor")
        st_ed_claim, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": editor_inv["code"], "email": "editor@example.com"},
        )
        self.assertEqual(st_ed_claim, 401)
        st_ed_rev, _, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites/revoke",
            body={"code": editor_inv["code"]},
            headers=owner_hdr,
        )
        self.assertEqual(st_ed_rev, 404)

        # Owner creates admin invite for teammate@example.com; re-inviting revokes old one
        st_i1, i1_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites",
            body={"email": "Teammate@Example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_i1, 200)
        inv1 = json.loads(i1_raw)["invite"]
        self.assertEqual(inv1["email"], "teammate@example.com")
        self.assertEqual(inv1["invitePath"], f"/admin?invite={inv1['code']}")
        self.assertGreater(inv1["expiresAt"], inv1["createdAt"])

        st_i2, i2_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites",
            body={"email": "teammate@example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_i2, 200)
        inv2_data = json.loads(i2_raw)
        inv2 = inv2_data["invite"]
        self.assertNotEqual(inv1["code"], inv2["code"])
        pending_codes = [i["code"] for i in inv2_data["overview"]["adminAccess"]["pendingInvites"]]
        self.assertEqual(pending_codes, [inv2["code"]])

        # Revoking old code fails (already revoked)
        st_old_rev, _, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites/revoke",
            body={"code": inv1["code"]},
            headers=owner_hdr,
        )
        self.assertEqual(st_old_rev, 404)

        # Passcode mode: wrong email rejected (403) without consuming invite
        st_wrong_email, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": inv2["code"], "email": "other@example.com"},
        )
        self.assertEqual(st_wrong_email, 403)

        # Passcode mode: non-ASCII invite code handled safely without 500
        st_unicode, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": "CÖDÉ", "email": "teammate@example.com"},
        )
        self.assertEqual(st_unicode, 401)

        # Passcode mode: matching email claims invite and grants admin session
        st_acc, acc_raw, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": inv2["code"], "email": "teammate@example.com"},
        )
        self.assertEqual(st_acc, 200)
        acc_data = json.loads(acc_raw)
        team_tok = acc_data["token"]
        self.assertEqual(acc_data["user"]["email"], "teammate@example.com")
        self.assertEqual(acc_data["user"]["role"], "admin")
        self.assertEqual(acc_data["overview"]["adminAccess"]["pendingInvites"], [])
        self.assertEqual(len(acc_data["overview"]["adminAccess"]["admins"]), 2)

        # Single-use: claiming same code again fails (401)
        st_reuse, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": inv2["code"], "email": "teammate@example.com"},
        )
        self.assertEqual(st_reuse, 401)

        # Duplicate invite for already-approved admin fails (409)
        st_dup, _, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites",
            body={"email": "teammate@example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_dup, 409)

        # Invited admin can load overview
        st_team_ov, _, _ = self._invoke(
            "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {team_tok}"}
        )
        self.assertEqual(st_team_ov, 200)

        # Owner account cannot be removed (403)
        st_rm_owner, _, _ = self._invoke(
            "POST",
            "/api/analytics/admins/remove",
            body={"email": ADMIN_EMAIL},
            headers={"Authorization": f"Bearer {team_tok}"},
        )
        self.assertEqual(st_rm_owner, 403)

        # Removing invited admin immediately invalidates their existing session token
        st_rm, rm_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admins/remove",
            body={"email": "teammate@example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_rm, 200)
        self.assertEqual(len(json.loads(rm_raw)["overview"]["adminAccess"]["admins"]), 1)

        st_revoked_tok, _, _ = self._invoke(
            "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {team_tok}"}
        )
        self.assertEqual(st_revoked_tok, 401)

        # Removing unknown/non-approved admin returns 404
        st_rm_missing, _, _ = self._invoke(
            "POST",
            "/api/analytics/admins/remove",
            body={"email": "teammate@example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_rm_missing, 404)

        # Uninvited user with role='admin' (no adminGrantedBy) is still rejected
        stale_admin = self.test_store.upsert_user("stale@example.com", "Stale", "admin")
        stale_tok = create_session_token(stale_admin)
        st_stale, _, _ = self._invoke(
            "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {stale_tok}"}
        )
        self.assertEqual(st_stale, 401)

        # Revoke endpoint revokes pending invite and blocks claiming it
        _, i3_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites",
            body={"email": "revoked@example.com"},
            headers=owner_hdr,
        )
        inv3 = json.loads(i3_raw)["invite"]
        st_rev, rev_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admin-invites/revoke",
            body={"code": inv3["code"]},
            headers=owner_hdr,
        )
        self.assertEqual(st_rev, 200)
        self.assertEqual(json.loads(rev_raw)["overview"]["adminAccess"]["pendingInvites"], [])
        st_claim_rev, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": inv3["code"], "email": "revoked@example.com"},
        )
        self.assertEqual(st_claim_rev, 401)

        # Expired invite rejected
        exp_inv = self.test_store.create_admin_invite("expired@example.com", ADMIN_EMAIL, ttl_ms=1000)
        with self.test_store.lock:
            for item in self.test_store.data["invites"]:
                if item["code"] == exp_inv["code"]:
                    item["expiresAt"] = 1
        st_exp, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": exp_inv["code"], "email": "expired@example.com"},
        )
        self.assertEqual(st_exp, 401)

    def test_production_google_admin_invite_acceptance_and_blocks(self):
        orig_verify = app_mod.verify_google_id_token
        try:
            app_mod.GOOGLE_CLIENT_ID = "prod-client.apps.googleusercontent.com"

            # Owner signs in with Google and invites two teammates
            app_mod.verify_google_id_token = lambda tok: {
                "email": ADMIN_EMAIL,
                "name": "Owner",
                "picture": "",
            }
            st_owner, owner_raw, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "owner-tok"})
            self.assertEqual(st_owner, 200)
            owner_hdr = {"Authorization": f"Bearer {json.loads(owner_raw)['token']}"}

            _, inv_a_raw, _ = self._invoke(
                "POST",
                "/api/analytics/admin-invites",
                body={"email": "alice@example.com"},
                headers=owner_hdr,
            )
            inv_a = json.loads(inv_a_raw)["invite"]

            _, inv_b_raw, _ = self._invoke(
                "POST",
                "/api/analytics/admin-invites",
                body={"email": "bob@example.com"},
                headers=owner_hdr,
            )
            inv_b = json.loads(inv_b_raw)["invite"]

            # Production strictly blocks invite code WITHOUT verified Google Sign-In (403)
            st_bypass, _, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"inviteCode": inv_a["code"], "email": "alice@example.com"},
            )
            self.assertEqual(st_bypass, 403)

            # Wrong Google email cannot claim Alice's invite (403) and does not consume it
            app_mod.verify_google_id_token = lambda tok: {
                "email": "eve@example.com",
                "name": "Eve",
                "picture": "",
            }
            st_eve, _, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"idToken": "eve-tok", "inviteCode": inv_a["code"]},
            )
            self.assertEqual(st_eve, 403)
            self.assertIsNotNone(self.test_store.find_active_invite(code=inv_a["code"], role="admin"))

            # Stale role='admin' user without adminGrantedBy is still blocked via Google (403)
            self.test_store.upsert_user("stale@example.com", "Stale", "admin")
            app_mod.verify_google_id_token = lambda tok: {
                "email": "stale@example.com",
                "name": "Stale",
                "picture": "",
            }
            st_stale, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "stale-tok"})
            self.assertEqual(st_stale, 403)

            # Alice accepts with Google + inviteCode
            app_mod.verify_google_id_token = lambda tok: {
                "email": "alice@example.com",
                "name": "Alice",
                "picture": "https://example.com/a.png",
            }
            st_alice, alice_raw, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"idToken": "alice-tok", "inviteCode": inv_a["code"]},
            )
            self.assertEqual(st_alice, 200)
            alice_tok = json.loads(alice_raw)["token"]
            alice_rec = self.test_store.get_user("alice@example.com")
            self.assertEqual(alice_rec["adminGrantedBy"], ADMIN_EMAIL)
            orig_granted_at = alice_rec["adminGrantedAt"]

            # Alice can sign in again with Google (without inviteCode) and keeps original adminGrantedAt
            st_alice2, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "alice-tok-2"})
            self.assertEqual(st_alice2, 200)
            self.assertEqual(self.test_store.get_user("alice@example.com")["adminGrantedAt"], orig_granted_at)

            # Bob accepts by matching verified Google email without passing inviteCode
            app_mod.verify_google_id_token = lambda tok: {
                "email": "bob@example.com",
                "name": "Bob",
                "picture": "",
            }
            st_bob, bob_raw, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "bob-tok"})
            self.assertEqual(st_bob, 200)
            self.assertEqual(json.loads(bob_raw)["user"]["email"], "bob@example.com")

            # After owner removes Alice, Alice's token fails (401) and Google re-login fails (403)
            st_rm_a, _, _ = self._invoke(
                "POST",
                "/api/analytics/admins/remove",
                body={"email": "alice@example.com"},
                headers=owner_hdr,
            )
            self.assertEqual(st_rm_a, 200)
            st_a_ov, _, _ = self._invoke(
                "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {alice_tok}"}
            )
            self.assertEqual(st_a_ov, 401)

            app_mod.verify_google_id_token = lambda tok: {
                "email": "alice@example.com",
                "name": "Alice",
                "picture": "",
            }
            st_a_relogin, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "alice-tok-3"})
            self.assertEqual(st_a_relogin, 403)

            # Revoking pending invite blocks Google login with it
            _, inv_c_raw, _ = self._invoke(
                "POST",
                "/api/analytics/admin-invites",
                body={"email": "carol@example.com"},
                headers=owner_hdr,
            )
            inv_c = json.loads(inv_c_raw)["invite"]
            self._invoke(
                "POST",
                "/api/analytics/admin-invites/revoke",
                body={"code": inv_c["code"]},
                headers=owner_hdr,
            )
            app_mod.verify_google_id_token = lambda tok: {
                "email": "carol@example.com",
                "name": "Carol",
                "picture": "",
            }
            st_c_rev, _, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"idToken": "carol-tok", "inviteCode": inv_c["code"]},
            )
            self.assertEqual(st_c_rev, 403)

            # Expired invite rejected via Google login
            exp_inv = self.test_store.create_admin_invite("dave@example.com", ADMIN_EMAIL, ttl_ms=1000)
            with self.test_store.lock:
                for item in self.test_store.data["invites"]:
                    if item["code"] == exp_inv["code"]:
                        item["expiresAt"] = 1
            app_mod.verify_google_id_token = lambda tok: {
                "email": "dave@example.com",
                "name": "Dave",
                "picture": "",
            }
            st_d_exp, _, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"idToken": "dave-tok", "inviteCode": exp_inv["code"]},
            )
            self.assertEqual(st_d_exp, 403)

            # Non-empty invalid inviteCode cannot silently succeed
            st_bad_code, _, _ = self._invoke(
                "POST",
                "/api/analytics/login",
                body={"idToken": "dave-tok", "inviteCode": "WRONGCODE123"},
            )
            self.assertEqual(st_bad_code, 403)
            self.assertIsNotNone(inv_b)
        finally:
            app_mod.verify_google_id_token = orig_verify

    def test_owner_names_an_approver_and_sees_when_github_access_is_left_over(self):
        def sign_in(body):
            return json.loads(self._invoke("POST", "/api/analytics/login", body=body)[1])

        owner = {"Authorization": f"Bearer {sign_in({'code': 'CHAI-ADMIN-TEST-99'})['token']}"}
        with mock.patch.object(app_mod, "production_approvers", return_value=[]) as approvers:
            status, raw, _ = self._invoke(
                "POST", "/api/analytics/admin-invites",
                body={"email": "amy@example.com", "githubLogin": "@Amy-Codes"}, headers=owner,
            )
            self.assertEqual(status, 200)
            invite = json.loads(raw)["invite"]
            self.assertTrue(invite["invitePath"].endswith("&approve=1"))
            approvers.assert_not_called()

            amy = sign_in({"inviteCode": invite["code"], "email": "amy@example.com"})
            entry = amy["overview"]["adminAccess"]["admins"][1]
            self.assertEqual((entry["githubLogin"], entry["approval"]), ("Amy-Codes", "waiting"))

            amy_header = {"Authorization": f"Bearer {amy['token']}"}
            status, _, _ = self._invoke(
                "POST", "/api/analytics/admin-invites",
                body={"email": "bob@example.com", "githubLogin": "bob"}, headers=amy_header,
            )
            self.assertEqual(status, 403, "only the owner chooses approvers")
            status, _, _ = self._invoke(
                "POST", "/api/analytics/admin-invites",
                body={"email": "bob@example.com", "githubLogin": "not a name"}, headers=owner,
            )
            self.assertEqual(status, 400)

            approvers.return_value = ["amy-codes"]
            access = app_mod.build_admin_access_payload()
            self.assertEqual(access["admins"][1]["approval"], "ready")
            self.assertEqual(access["staleApprovers"], [])

            self._invoke("POST", "/api/analytics/admins/remove", body={"email": "amy@example.com"}, headers=owner)
            self.assertEqual(app_mod.build_admin_access_payload()["staleApprovers"], ["Amy-Codes"])

    def test_remove_admin_revokes_pending_invites_created_by_removed_admin(self):
        # Login as owner and invite Alice
        _, login_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-ADMIN-TEST-99"})
        owner_hdr = {"Authorization": f"Bearer {json.loads(login_raw)['token']}"}

        _, alice_inv_raw, _ = self._invoke(
            "POST", "/api/analytics/admin-invites", body={"email": "alice@example.com"}, headers=owner_hdr
        )
        alice_inv = json.loads(alice_inv_raw)["invite"]
        st_alice, alice_raw, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": alice_inv["code"], "email": "alice@example.com"},
        )
        self.assertEqual(st_alice, 200)
        alice_hdr = {"Authorization": f"Bearer {json.loads(alice_raw)['token']}"}

        # Alice creates a pending admin invite for Bob, a used admin invite for Carol, and a pending editor invite
        _, bob_inv_raw, _ = self._invoke(
            "POST", "/api/analytics/admin-invites", body={"email": "bob@example.com"}, headers=alice_hdr
        )
        bob_inv = json.loads(bob_inv_raw)["invite"]
        # Verify creator matching is case-insensitive / trimmed
        with self.test_store.lock:
            for item in self.test_store.data["invites"]:
                if item["code"] == bob_inv["code"]:
                    item["createdBy"] = "  ALICE@EXAMPLE.COM  "

        _, carol_inv_raw, _ = self._invoke(
            "POST", "/api/analytics/admin-invites", body={"email": "carol@example.com"}, headers=alice_hdr
        )
        carol_inv = json.loads(carol_inv_raw)["invite"]
        st_carol, carol_raw, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": carol_inv["code"], "email": "carol@example.com"},
        )
        self.assertEqual(st_carol, 200)
        carol_tok = json.loads(carol_raw)["token"]

        editor_inv = self.test_store.create_invite("editor-by-alice@example.com", "alice@example.com", role="editor")

        # Owner creates a pending admin invite for Dave (must stay active when Alice is removed)
        _, dave_inv_raw, _ = self._invoke(
            "POST", "/api/analytics/admin-invites", body={"email": "dave@example.com"}, headers=owner_hdr
        )
        dave_inv = json.loads(dave_inv_raw)["invite"]

        # Remove Alice -> Bob's pending admin invite created by Alice must be revoked
        st_rm, rm_raw, _ = self._invoke(
            "POST",
            "/api/analytics/admins/remove",
            body={"email": "alice@example.com"},
            headers=owner_hdr,
        )
        self.assertEqual(st_rm, 200)
        pending_codes = [i["code"] for i in json.loads(rm_raw)["overview"]["adminAccess"]["pendingInvites"]]
        self.assertNotIn(bob_inv["code"], pending_codes)
        self.assertIn(dave_inv["code"], pending_codes)
        self.assertIsNone(self.test_store.find_active_invite(code=bob_inv["code"], role="admin"))
        self.assertIsNotNone(self.test_store.find_active_invite(code=dave_inv["code"], role="admin"))

        st_bob_claim, _, _ = self._invoke(
            "POST",
            "/api/analytics/login",
            body={"inviteCode": bob_inv["code"], "email": "bob@example.com"},
        )
        self.assertEqual(st_bob_claim, 401)

        # Already-used admin invite created by Alice is untouched and Carol stays admin
        stored_carol_inv = next(i for i in self.test_store.list_invites() if i["code"] == carol_inv["code"])
        self.assertFalse(stored_carol_inv["revoked"])
        st_carol_ov, _, _ = self._invoke(
            "GET", "/api/analytics/overview", headers={"Authorization": f"Bearer {carol_tok}"}
        )
        self.assertEqual(st_carol_ov, 200)

        # Non-admin pending invite created by Alice is untouched
        self.assertIsNotNone(self.test_store.find_active_invite(code=editor_inv["code"]))

    def test_legacy_admin_invites_without_email_and_expiry_rejected(self):
        import time

        future_ms = int(time.time() * 1000) + 3_600_000
        legacy_create = self.test_store.create_invite("legacy@example.com", ADMIN_EMAIL, role="admin")
        editor_legacy = self.test_store.create_invite("ed-legacy@example.com", ADMIN_EMAIL, role="editor")
        bad_records = [
            {"code": "LEGACYNOEXP1", "email": "noexp@example.com", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "usedBy": None, "usedAt": None, "revoked": False},
            {"code": "LEGACYZERO01", "email": "zeroexp@example.com", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "expiresAt": 0, "usedBy": None, "usedAt": None, "revoked": False},
            {"code": "LEGACYBADEX1", "email": "badexp@example.com", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "expiresAt": "never", "usedBy": None, "usedAt": None, "revoked": False},
            {"code": "LEGACYBOOL01", "email": "boolexp@example.com", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "expiresAt": True, "usedBy": None, "usedAt": None, "revoked": False},
            {"code": "LEGACYNOEML1", "email": "", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "expiresAt": future_ms, "usedBy": None, "usedAt": None, "revoked": False},
            {"code": "LEGACYSPCE01", "email": "   ", "role": "admin", "createdBy": ADMIN_EMAIL, "createdAt": 1, "expiresAt": future_ms, "usedBy": None, "usedAt": None, "revoked": False},
            legacy_create,
        ]
        with self.test_store.lock:
            self.test_store.data["invites"].extend(r for r in bad_records if r is not legacy_create)

        # None appear as pending or match store lookups / mark_invite_used
        self.assertEqual(self.test_store.list_pending_admin_invites(), [])
        for rec in bad_records:
            code = rec["code"]
            email = (rec.get("email") or "").strip().lower() or "anyone@example.com"
            self.assertIsNone(self.test_store.find_active_invite(code=code, role="admin"))
            self.assertIsNone(self.test_store.find_active_invite(code=code))
            if (rec.get("email") or "").strip():
                self.assertIsNone(self.test_store.find_active_invite(email=email, role="admin"))
            self.assertIsNone(self.test_store.mark_invite_used(code, email, role="admin"))
            st_pass, _, _ = self._invoke(
                "POST", "/api/analytics/login", body={"inviteCode": code, "email": email}
            )
            self.assertEqual(st_pass, 401)

        # Non-admin invite without expiresAt remains unaffected
        self.assertIsNotNone(self.test_store.find_active_invite(code=editor_legacy["code"]))

        # Sign-in path in server/app.py also rejects incomplete/expired records even if returned by store
        orig_verify = app_mod.verify_google_id_token
        try:
            app_mod.GOOGLE_CLIENT_ID = "prod-client.apps.googleusercontent.com"
            app_mod.verify_google_id_token = lambda tok: {
                "email": "someone@example.com",
                "name": "Someone",
                "picture": "",
            }
            app_mod.rate_limiter = type(self._orig_limiter)()
            for rec in bad_records:
                code = rec["code"]
                st_g, _, _ = self._invoke(
                    "POST", "/api/analytics/login", body={"idToken": "tok", "inviteCode": code}
                )
                self.assertEqual(st_g, 403)
            st_g_email, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "tok"})
            self.assertEqual(st_g_email, 403)

            app_mod.rate_limiter = type(self._orig_limiter)()
            for forged in (
                {"code": "FORGED1", "email": "", "role": "admin", "expiresAt": future_ms},
                {"code": "FORGED2", "email": "someone@example.com", "role": "admin"},
                {"code": "FORGED3", "email": "someone@example.com", "role": "admin", "expiresAt": 1},
            ):
                with mock.patch.object(self.test_store, "find_active_invite", return_value=forged):
                    st_gc, _, _ = self._invoke(
                        "POST", "/api/analytics/login", body={"idToken": "tok", "inviteCode": forged["code"]}
                    )
                    self.assertEqual(st_gc, 403)
                    st_ge, _, _ = self._invoke("POST", "/api/analytics/login", body={"idToken": "tok"})
                    self.assertEqual(st_ge, 403)
                    with mock.patch.object(app_mod, "GOOGLE_CLIENT_ID", ""):
                        st_pc, _, _ = self._invoke(
                            "POST",
                            "/api/analytics/login",
                            body={"inviteCode": forged["code"], "email": "someone@example.com"},
                        )
                        self.assertEqual(st_pc, 401)
        finally:
            app_mod.verify_google_id_token = orig_verify

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_admin_access_ui_and_invite_auth_gate(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");
            const flush = () => new Promise(setImmediate);
            const response = (status, data) => ({ ok: status < 400, status, json: async () => data });

            function makeHarness({ search, config, overview, onFetch, onOverview }) {
              const container = { innerHTML: "" };
              const listeners = {};
              const copied = [];
              const emailInput = {
                id: "admin-invite-email",
                value: "",
                selectionStart: 0,
                selectionEnd: 0,
                selectionDirection: "none",
                scrollTop: 0,
                matches: (sel) => sel.includes("[data-admin-invite-email]"),
                focus: () => {},
                setSelectionRange: (s, e) => { emailInput.selectionStart = s; emailInput.selectionEnd = e; },
                addEventListener: (ev, fn) => { listeners[`email:${ev}`] = fn; },
              };
              let activeEl = null;
              let timerFn = null;
              const register = (key) => {
                const obj = {
                  dataset: {},
                  value: "",
                  addEventListener: (ev, fn) => { listeners[`${key}:${ev}`] = fn; },
                  focus: () => {},
                };
                return obj;
              };
              const toggleBtn = register("toggle");
              const inviteForm = register("inviteForm");
              const inviteLoginForm = register("inviteLoginForm");
              const codeInput = register("inviteLoginCode");
              const loginEmailInput = register("inviteLoginEmail");
              let revokeButtons = [];
              let removeButtons = [];
              let copyButtons = [];
              const doc = {
                get activeElement() { return activeEl; },
                visibilityState: "visible",
                getElementById: (id) => {
                  if (id === "admin-analytics-root") return container;
                  if (id === "admin-google-btn" && container.innerHTML.includes(id)) return { innerHTML: "" };
                  if (id === "btn-toggle-admin-access" && container.innerHTML.includes(id)) return toggleBtn;
                  if (id === "admin-invite-form" && container.innerHTML.includes(id)) return inviteForm;
                  if (id === "admin-invite-email" && container.innerHTML.includes(id)) return emailInput;
                  if (id === "admin-invite-login-form" && container.innerHTML.includes(id)) return inviteLoginForm;
                  if (id === "admin-invite-login-code" && container.innerHTML.includes(id)) return codeInput;
                  if (id === "admin-invite-login-email" && container.innerHTML.includes(id)) return loginEmailInput;
                  return null;
                },
                querySelectorAll: (sel) => {
                  if (sel === "[data-admin-invite-email]" && container.innerHTML.includes("data-admin-invite-email")) return [emailInput];
                  if (sel === "[data-revoke-invite]") {
                    revokeButtons = [...container.innerHTML.matchAll(/data-revoke-invite="([^"]+)"(?:\s+data-revoke-email="([^"]*)")?/g)].map((m) => {
                      const b = { dataset: { revokeInvite: m[1], revokeEmail: m[2] || "" }, addEventListener: (ev, fn) => { b[ev] = fn; } };
                      return b;
                    });
                    return revokeButtons;
                  }
                  if (sel === "[data-remove-admin]") {
                    removeButtons = [...container.innerHTML.matchAll(/data-remove-admin="([^"]+)"/g)].map((m) => {
                      const b = { dataset: { removeAdmin: m[1] }, addEventListener: (ev, fn) => { b[ev] = fn; } };
                      return b;
                    });
                    return removeButtons;
                  }
                  if (sel === "[data-copy-invite]") {
                    copyButtons = [...container.innerHTML.matchAll(/data-copy-invite="([^"]+)"\s+data-copy-path="([^"]+)"/g)].map((m) => {
                      const b = { dataset: { copyInvite: m[1], copyPath: m[2] }, addEventListener: (ev, fn) => { b[ev] = fn; } };
                      return b;
                    });
                    return copyButtons;
                  }
                  return [];
                },
                addEventListener: () => {},
                createElement: () => ({ onload: null, onerror: null, setAttribute: () => {} }),
                head: { appendChild: () => {} },
                body: { appendChild: () => {}, removeChild: () => {} },
              };
              const googleCalls = [];
              let googleCallback = null;
              const confirmCalls = [];
              let nextConfirm = true;
              const win = {
                location: { origin: "https://chillinwithchai.fun", search: search || "", reload: () => {} },
                confirm: (msg) => { confirmCalls.push(msg); return nextConfirm; },
                google: {
                  accounts: {
                    id: {
                      initialize: (cfg) => { googleCallback = cfg.callback; },
                      renderButton: () => {},
                    },
                  },
                },
              };
              const ctx = vm.createContext({
                window: win,
                document: doc,
                URLSearchParams,
                navigator: { clipboard: { writeText: async (t) => { copied.push(t); } } },
                setInterval: (fn) => { timerFn = fn; return 1; },
                clearInterval: () => {},
                setTimeout: () => 1,
                clearTimeout: () => {},
                fetch: async (url, opts) => {
                  if (url === "/api/analytics/config") return response(200, config);
                  if (url.startsWith("/api/analytics/overview?")) {
                    onOverview?.();
                    return response(200, overview);
                  }
                  return onFetch(url, opts, googleCalls);
                },
              });
              vm.runInContext(source, ctx);
              return {
                admin: ctx.window.ChaiAdmin,
                container,
                listeners,
                copied,
                emailInput,
                codeInput,
                loginEmailInput,
                setActive: (el) => { activeEl = el; },
                getTimer: () => timerFn,
                getRevokeButtons: () => revokeButtons,
                getRemoveButtons: () => removeButtons,
                getCopyButtons: () => copyButtons,
                getGoogleCallback: () => googleCallback,
                confirmCalls,
                setNextConfirm: (val) => { nextConfirm = val; },
              };
            }

            (async () => {
              // 1. Production auth gate with ?invite=CODE shows banner, hides passcode form, passes inviteCode to Google login
              const prodLogins = [];
              const prod = makeHarness({
                search: "?invite=TESTCODE",
                config: { googleEnabled: true, googleClientId: "cid", passcodeEnabled: false, authenticated: false },
                overview: {},
                onFetch: async (url, opts) => {
                  if (url === "/api/analytics/login") {
                    prodLogins.push(JSON.parse(opts.body));
                    return response(200, { token: "tok", user: { email: "new@example.com", name: "New", role: "admin" }, overview: { health: { status: "ok" }, adminAccess: { admins: [], pendingInvites: [] } } });
                  }
                  return response(404, {});
                },
              });
              prod.admin.mountFullView();
              await flush();
              await flush();
              assert.match(prod.container.innerHTML, /You are invited as an admin\. Sign in to accept\./);
              assert.ok(!prod.container.innerHTML.includes("admin-code-form"));
              assert.ok(!prod.container.innerHTML.includes("admin-invite-login-form"));
              assert.ok(prod.container.innerHTML.includes("admin-google-btn"));
              assert.ok(prod.getGoogleCallback());
              await prod.getGoogleCallback()({ credential: "gid-123" });
              await flush();
              assert.deepEqual(prodLogins, [{ idToken: "gid-123", inviteCode: "TESTCODE" }]);

              // 1b. Default (non-invite) auth gate uses updated admin wording (not "Owner Only")
              const defGate = makeHarness({
                search: "",
                config: { googleEnabled: false, passcodeEnabled: false, authenticated: false },
                overview: {},
                onFetch: async () => response(404, {}),
              });
              defGate.admin.mountFullView();
              await flush();
              assert.match(defGate.container.innerHTML, /Admins Only/);
              assert.ok(!/Owner Only/i.test(defGate.container.innerHTML));
              assert.match(defGate.container.innerHTML, /owner and invited admins/i);
              assert.match(defGate.container.innerHTML, /Admin authentication is not configured/);

              // 2. Passcode mode auth gate with ?invite=CODE submits inviteCode + email
              const passLogins = [];
              const pass = makeHarness({
                search: "?invite=LOCALCODE",
                config: { googleEnabled: false, passcodeEnabled: true, authenticated: false },
                overview: {},
                onFetch: async (url, opts) => {
                  passLogins.push(JSON.parse(opts.body));
                  return response(200, { token: "t2", user: { email: "team@example.com", name: "Team", role: "admin" }, overview: { health: { status: "ok" }, adminAccess: { admins: [], pendingInvites: [] } } });
                },
              });
              pass.admin.mountFullView();
              await flush();
              assert.match(pass.container.innerHTML, /You are invited as an admin\. Sign in to accept\./);
              assert.match(pass.container.innerHTML, /id="admin-invite-login-form"/);
              assert.match(pass.container.innerHTML, /value="LOCALCODE"/);
              pass.codeInput.value = "LOCALCODE";
              pass.loginEmailInput.value = "team@example.com";
              await pass.listeners["inviteLoginForm:submit"]({ preventDefault: () => {} });
              await flush();
              assert.deepEqual(passLogins, [{ inviteCode: "LOCALCODE", email: "team@example.com" }]);

              // 3. Authenticated dashboard: collapsed by default, expand, invite, copy, revoke, remove, and refresh skips focused input
              let overviewCalls = 0;
              const baseOverview = {
                health: { status: "ok", activeRooms: 0, activePlayers: 0, activeSse: 0, uniqueLiveIps: 0, uptimeSeconds: 10 },
                summary: {},
                games: [],
                liveRooms: [],
                feedback: { total: 0, bugs: 0, features: 0, recent: [] },
                adminAccess: {
                  admins: [
                    { email: "owner@example.com", name: "Owner", isOwner: true, grantedBy: "", grantedAt: 1 },
                    { email: "helper@example.com", name: "Helper", isOwner: false, grantedBy: "owner@example.com", grantedAt: 2 },
                  ],
                  pendingInvites: [],
                },
              };
              const afterInvite = structuredClone(baseOverview);
              afterInvite.adminAccess.pendingInvites = [
                { code: "INV123456789", email: "friend@example.com", createdBy: "owner@example.com", expiresAt: Date.now() + 86400000 * 7, invitePath: "/admin?invite=INV123456789" },
              ];
              const dash = makeHarness({
                search: "",
                config: { googleEnabled: false, passcodeEnabled: true, authenticated: true, user: { email: "owner@example.com", name: "Owner", role: "admin" } },
                overview: baseOverview,
                onOverview: () => { overviewCalls += 1; },
                onFetch: async (url, opts) => {
                  const body = JSON.parse(opts.body || "{}");
                  if (url === "/api/analytics/admin-invites") {
                    assert.equal(body.email, "friend@example.com");
                    return response(200, { invite: afterInvite.adminAccess.pendingInvites[0], overview: afterInvite });
                  }
                  if (url === "/api/analytics/admin-invites/revoke") {
                    assert.equal(body.code, "INV123456789");
                    return response(200, { overview: baseOverview });
                  }
                  if (url === "/api/analytics/admins/remove") {
                    assert.equal(body.email, "helper@example.com");
                    const afterRemove = structuredClone(baseOverview);
                    afterRemove.adminAccess.admins = [baseOverview.adminAccess.admins[0]];
                    return response(200, { overview: afterRemove });
                  }
                  return response(404, {});
                },
              });
              dash.admin.mountFullView();
              await flush();
              await flush();
              assert.match(dash.container.innerHTML, /Admin Access/);
              assert.match(dash.container.innerHTML, /2 admins · 0 pending/);
              assert.match(dash.container.innerHTML, /aria-expanded="false"/);
              assert.ok(!dash.container.innerHTML.includes("id=\"admin-invite-email\""));

              // Expand Admin Access
              dash.listeners["toggle:click"]();
              assert.match(dash.container.innerHTML, /aria-expanded="true"/);
              assert.match(dash.container.innerHTML, /No pending invites\./);
              assert.match(dash.container.innerHTML, /Invite Admin/);
              assert.match(dash.container.innerHTML, /Owner/);
              assert.ok(!dash.container.innerHTML.includes('data-remove-admin="owner@example.com"'));
              assert.ok(dash.container.innerHTML.includes('data-remove-admin="helper@example.com"'));

              // Typing keeps value and skips auto-refresh while focused
              const callsBeforeTyping = overviewCalls;
              dash.emailInput.value = "draft@example.com";
              dash.listeners["email:input"]();
              dash.setActive(dash.emailInput);
              dash.getTimer()();
              await flush();
              assert.equal(overviewCalls, callsBeforeTyping);

              // When unfocused, auto-refresh runs and preserves typed email + expanded state
              dash.setActive(null);
              dash.getTimer()();
              await flush();
              assert.equal(overviewCalls, callsBeforeTyping + 1);
              assert.match(dash.container.innerHTML, /aria-expanded="true"/);
              assert.match(dash.container.innerHTML, /value="draft@example\.com"/);

              // Create invite
              dash.emailInput.value = "friend@example.com";
              dash.listeners["email:input"]();
              await dash.listeners["inviteForm:submit"]({ preventDefault: () => {} });
              await flush();
              assert.match(dash.container.innerHTML, /https:\/\/chillinwithchai\.fun\/admin\?invite=INV123456789/);
              assert.match(dash.container.innerHTML, /2 admins · 1 pending/);

              // Copy Link
              await dash.getCopyButtons()[0].click();
              await flush();
              assert.deepEqual(dash.copied, ["https://chillinwithchai.fun/admin?invite=INV123456789"]);

              // Revoke asks for confirmation; cancelling leaves invite active
              dash.setNextConfirm(false);
              await dash.getRevokeButtons()[0].click();
              await flush();
              assert.equal(dash.confirmCalls.length, 1);
              assert.match(dash.confirmCalls[0], /friend@example\.com/);
              assert.ok(dash.container.innerHTML.includes("Invite ready for friend@example.com"));
              assert.match(dash.container.innerHTML, /2 admins · 1 pending/);

              // Confirming Revoke clears created invite box and pending row
              dash.setNextConfirm(true);
              await dash.getRevokeButtons()[0].click();
              await flush();
              assert.equal(dash.confirmCalls.length, 2);
              assert.match(dash.container.innerHTML, /No pending invites\./);
              assert.ok(!dash.container.innerHTML.includes("Invite ready for friend@example.com"));

              // Remove asks for confirmation; cancelling leaves admin active
              dash.setNextConfirm(false);
              await dash.getRemoveButtons()[0].click();
              await flush();
              assert.equal(dash.confirmCalls.length, 3);
              assert.match(dash.confirmCalls[2], /helper@example\.com/);
              assert.match(dash.confirmCalls[2], /pending admin invites/i);
              assert.ok(dash.container.innerHTML.includes('data-remove-admin="helper@example.com"'));

              // Confirming Remove removes invited admin
              dash.setNextConfirm(true);
              await dash.getRemoveButtons()[0].click();
              await flush();
              assert.equal(dash.confirmCalls.length, 4);
              assert.match(dash.container.innerHTML, /1 admin · 0 pending/);
              assert.ok(!dash.container.innerHTML.includes('data-remove-admin="helper@example.com"'));
            })().catch((err) => { console.error(err); process.exit(1); });
        """
        res = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_work_in_progress_has_one_row_for_each_issue(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");
            const flush = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate); };
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            const overview = {
              health: { gitSha: "a".repeat(40) },
              feedback: {
                githubConfigured: true,
                issues: [
                  {
                    number: 260, title: "Single issue title", kind: "feature", priority: "prioritized", isPrioritized: true,
                    votes: 4, url: "https://example.com/issues/260", claim: { owner: "dobbybud", label: "Team Ginger (@dobbybud)" },
                  },
                  {
                    number: 269, title: "Second PR issue", kind: "bug", priority: "P1", isPrioritized: true,
                    votes: 5, url: "https://example.com/issues/269", claim: { owner: "dobbybud", label: "Team Ginger (@dobbybud)" },
                  },
                  {
                    number: 267, title: "First PR issue", kind: "bug", priority: "P0", isPrioritized: true,
                    votes: 9, url: "https://example.com/issues/267", claim: { owner: "dobbybud", label: "Team Ginger (@dobbybud)" },
                  },
                  {
                    number: 271, title: "Triple one", kind: "bug", priority: "P0", isPrioritized: true,
                    votes: 2, url: "https://example.com/issues/271", claim: { owner: "clove", label: "Team Clove (@clove)" },
                  },
                  {
                    number: 272, title: "Triple two", kind: "bug", priority: "P1", isPrioritized: true,
                    votes: 2, url: "https://example.com/issues/272", claim: { owner: "clove", label: "Team Clove (@clove)" },
                  },
                  {
                    number: 273, title: "Triple three", kind: "enhancement", priority: "prioritized", isPrioritized: true,
                    votes: 1, url: "https://example.com/issues/273", claim: { owner: "clove", label: "Team Clove (@clove)" },
                  },
                ],
                closedIssues: [
                  {
                    number: 250, title: "Merged first", kind: "bug", priority: "P0", isPrioritized: true,
                    url: "https://example.com/issues/250",
                  },
                  {
                    number: 251, title: "Merged second", kind: "bug", priority: "prioritized", isPrioritized: true,
                    url: "https://example.com/issues/251",
                  },
                ],
              },
              deployment: {
                stagingGitSha: "b".repeat(40),
                stagingReachable: true,
                openPrs: [
                  {
                    number: 268, title: "Single PR", url: "https://example.com/pull/268", draft: false,
                    branch: "fix/issue-260", linkedIssueNumber: 260, linkedIssueNumbers: [260],
                  },
                  {
                    number: 274, title: "Pair PR", url: "https://example.com/pull/274", draft: false,
                    branch: "fix/issue-267", linkedIssueNumber: 267, linkedIssueNumbers: [267, 269],
                  },
                  {
                    number: 280, title: "Triple PR", url: "https://example.com/pull/280", draft: true,
                    branch: "fix/issue-271", linkedIssueNumber: 271, linkedIssueNumbers: [271, 272, 273],
                  },
                ],
                mergedPrs: [
                  {
                    number: 265, title: "Merged pair PR", url: "https://example.com/pull/265", live: false, onStaging: true,
                    branch: "fix/issue-250", linkedIssueNumber: 250, linkedIssueNumbers: [250, 251],
                    release: { state: "queued", url: "https://example.com/run" },
                  },
                ],
              },
            };

            const container = {};
            const context = vm.createContext({
              window: { location: {} },
              document: { getElementById: (id) => (id === "admin-analytics-root" ? container : null), querySelectorAll: () => [] },
              setInterval: () => 1,
              clearInterval: () => {},
              fetch: async (url) => response(url === "/api/analytics/config" ? { authenticated: true } : overview),
            });
            vm.runInContext(source, context);
            const admin = context.window.ChaiAdmin;
            (async () => {
              admin.setActiveTab("releases", { silent: true });
              admin.mountFullView();
              await flush();
              const html = container.innerHTML;
              const tbody = html.split('<table class="admin-table admin-releases-table">')[1].split("<tbody>")[1].split("</tbody>")[0];
              const rows = tbody.split("<tr>").slice(1);
              // One row for each issue, by stage and priority. A PR that fixes several is on several rows.
              const shown = rows.map((row) => [
                row.match(/<strong>#(\d+)</)[1], row.match(/PR #(\d+)/)[1], row.match(/admin-rel-title">([^<]*)</)[1],
              ]);
              assert.deepEqual(shown, [
                ["250", "265", "Merged first"],
                ["251", "265", "Merged second"],
                ["267", "274", "First PR issue"],
                ["271", "280", "Triple one"],
                ["269", "274", "Second PR issue"],
                ["272", "280", "Triple two"],
                ["260", "268", "Single issue title"],
                ["273", "280", "Triple three"],
              ]);
              assert.match(rows[0], /🔥 P0/);
              assert.match(rows[1], /✓ Prioritized/);
              assert.match(rows[2], /is-p0-active" data-set-issue-priority="267"/);
              assert.match(rows[4], /is-p1-active" data-set-issue-priority="269"/);
              rows.forEach((row) => assert.equal(row.split("admin-rel-title").length, 2));
            })().catch((err) => { console.error(err); process.exit(1); });
        """
        res = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
