"""Unit and HTTP integration tests for Staging evidence storage, ingestion, and admin viewer."""

import http.client
import json
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.auth import create_session_token
from server.staging_evidence import (
    EvidenceError,
    MAX_SCREEN_BYTES,
    MAX_SCREENS_PER_SHA,
    PayloadTooLargeError,
    ScreenLimitError,
    StagingEvidenceStore,
    is_valid_png,
    is_valid_screen_filename,
    is_valid_sha,
    render_evidence_html,
)
from server.store import ADMIN_EMAIL, ArcadeStore

KEY = "evidence-test-key-0123456789-0123456789"
SHA_A = "a" * 40
SHA_B = "b" * 40


def make_png(width: int = 1, height: int = 1) -> bytes:
    """Build a minimal valid PNG image using only the Python standard library."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = b"".join(b"\x00" + b"\x11\x22\x33" * width for _ in range(height))
    idat = zlib.compress(raw_scanlines)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


VALID_PNG = make_png(2, 2)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TestStagingEvidenceStore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "staging-evidence"
        self.evidence = StagingEvidenceStore(self.root)

    def test_validation_helpers(self):
        self.assertTrue(is_valid_sha(SHA_A))
        self.assertFalse(is_valid_sha("a" * 39))
        self.assertFalse(is_valid_sha("A" * 40))
        self.assertFalse(is_valid_sha("../" + "a" * 37))

        self.assertTrue(is_valid_screen_filename("before-front-phone.png"))
        self.assertFalse(is_valid_screen_filename("../escape.png"))
        self.assertFalse(is_valid_screen_filename("sub/screen.png"))
        self.assertFalse(is_valid_screen_filename("screen.jpg"))
        self.assertFalse(is_valid_screen_filename(".hidden.png"))

        self.assertTrue(is_valid_png(VALID_PNG))
        self.assertFalse(is_valid_png(b"not-a-png"))
        self.assertFalse(is_valid_png(b"\x89PNG\r\n\x1a\n" + b"0" * 20))

    def test_atomic_save_and_read_report_and_screens(self):
        res_screen = self.evidence.save_screen(SHA_A, "before-home.png", VALID_PNG)
        self.assertTrue(res_screen["ok"])
        self.assertEqual(res_screen["url"], f"/admin/evidence/{SHA_A}/before-home.png")
        self.assertFalse(self.evidence.has_evidence(SHA_A))

        report = {"status": "pass", "issues": [{"number": 12, "title": "Fix layout", "result": "pass"}]}
        res_report = self.evidence.save_report(SHA_A, report)
        self.assertTrue(res_report["ok"])
        self.assertEqual(res_report["evidenceUrl"], f"/admin/evidence/{SHA_A}")
        self.assertTrue(self.evidence.has_evidence(SHA_A))

        self.assertEqual(self.evidence.get_report(SHA_A), report)
        self.assertEqual(self.evidence.get_screen(SHA_A, "before-home.png"), VALID_PNG)
        self.assertEqual(self.evidence.list_screens(SHA_A), ["before-home.png"])
        # No stray temp files remain after atomic writes
        stray = [p.name for p in (self.root / SHA_A).iterdir() if p.name.startswith(".tmp-")]
        self.assertEqual(stray, [])

    def test_screen_size_and_count_limits(self):
        too_big = VALID_PNG + b"\x00" * (MAX_SCREEN_BYTES - len(VALID_PNG) + 1)
        with self.assertRaises(PayloadTooLargeError):
            self.evidence.save_screen(SHA_A, "huge.png", too_big)

        with self.assertRaises(EvidenceError):
            self.evidence.save_screen(SHA_A, "bad.png", b"<html>nope</html>")

        for i in range(MAX_SCREENS_PER_SHA):
            self.evidence.save_screen(SHA_A, f"shot-{i:02d}.png", VALID_PNG)
        # Overwriting an existing screen at cap still succeeds
        self.evidence.save_screen(SHA_A, "shot-00.png", VALID_PNG)
        # Adding a 61st distinct screen fails
        with self.assertRaises(ScreenLimitError):
            self.evidence.save_screen(SHA_A, "shot-60.png", VALID_PNG)

    def test_auto_prunes_beyond_newest_ten_releases(self):
        shas = [f"{i:040x}" for i in range(1, 14)]
        for sha in shas:
            self.evidence.save_report(sha, {"status": "pass", "sha": sha})
        kept = self.evidence.list_releases()
        self.assertEqual(len(kept), 10)
        self.assertEqual(set(kept), set(shas[-10:]))
        for old_sha in shas[:3]:
            self.assertFalse((self.root / old_sha).exists())

    def test_html_renderer_escapes_untrusted_content_and_supports_themes(self):
        report = {
            "status": "fail",
            "beforeSha": SHA_B,
            "stageRunUrl": "https://github.com/sivaedupuganti/chilling-with-chai/actions/runs/123",
            "stagingUrl": "javascript:alert(1)",
            "e2e": {"status": "pass", "passed": 16, "failed": 0, "summary": "All <script>bad</script> games passed."},
            "checks": {"dom": {"ok": True, "viewsChecked": 6}, "fullRoom40": {"ok": True, "players": 40}},
            "issues": [
                {
                    "number": 42,
                    "pr": 43,
                    "title": 'Fix <img src=x onerror=alert(1)> "quote"',
                    "result": "fail",
                    "items": [{"result": "fail", "text": "Overflow on 320px"}],
                    "screens": [{"label": "Phone lobby", "before": "before-42.png", "after": "after-42.png"}],
                }
            ],
        }
        rendered = render_evidence_html(SHA_A, report, ["before-42.png", "after-42.png", "extra-40p.png"])
        self.assertIn('html[data-theme="dark"]', rendered)
        self.assertIn("ev-theme-btn", rendered)
        self.assertNotIn("<script>bad</script>", rendered)
        self.assertNotIn("<img src=x onerror=alert(1)>", rendered)
        self.assertNotIn("javascript:alert(1)", rendered)
        self.assertIn("&lt;script&gt;bad&lt;/script&gt;", rendered)
        self.assertIn(f"/admin/evidence/{SHA_A}/before-42.png", rendered)
        self.assertIn(f"/admin/evidence/{SHA_A}/after-42.png", rendered)
        self.assertIn(f"/admin/evidence/{SHA_A}/extra-40p.png", rendered)
        self.assertIn("40-player check (40p): pass", rendered)


class TestStagingEvidenceHTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_dir = Path(tmp.name)
        self.store = ArcadeStore(self.tmp_dir / "arcade.json")
        self.evidence = StagingEvidenceStore(self.tmp_dir / "staging-evidence")
        admin_user = self.store.upsert_user(ADMIN_EMAIL, "Arcade Admin", "admin")
        self.admin_cookie = f"chai_admin_session={create_session_token(admin_user)}"

        for patcher in (
            patch.object(app_mod, "store", self.store),
            patch.object(app_mod, "staging_evidence", self.evidence),
            patch.object(app_mod, "rate_limiter", type(app_mod.rate_limiter)()),
            patch.dict(os.environ, {"STAGING_EVIDENCE_KEY": KEY, "APP_ENV": "production"}, clear=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        server = app_mod.ArcadeHTTPServer(("127.0.0.1", 0), app_mod.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        self.opener = urllib.request.build_opener(_NoRedirectHandler)

    def _call(self, path: str, *, method: str = "GET", headers=None, data=None):
        req_headers = {"User-Agent": "Mozilla/5.0", **(headers or {})}
        if isinstance(data, dict):
            data = json.dumps(data).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        request = urllib.request.Request(self.base + path, data=data, headers=req_headers, method=method)
        try:
            with self.opener.open(request, timeout=5) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as err:
            with err:
                return err.code, dict(err.headers.items()), err.read()

    def test_upload_and_admin_view_end_to_end(self):
        st, _, raw = self._call(
            f"/api/staging-evidence/{SHA_A}/screen/before-home.png",
            method="POST",
            headers={"X-Evidence-Key": KEY, "Content-Type": "image/png"},
            data=VALID_PNG,
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["url"], f"/admin/evidence/{SHA_A}/before-home.png")

        report = {
            "status": "pass",
            "beforeSha": SHA_B,
            "e2e": {"status": "pass", "passed": 16, "failed": 0},
            "issues": [
                {
                    "number": 7,
                    "title": "Check home screen",
                    "result": "pass",
                    "screens": [{"label": "Home", "before": "before-home.png", "after": "before-home.png"}],
                }
            ],
        }
        st, _, raw = self._call(
            f"/api/staging-evidence/{SHA_A}",
            method="POST",
            headers={"X-Evidence-Key": KEY},
            data=report,
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["evidenceUrl"], f"/admin/evidence/{SHA_A}")

        # Unauthenticated GET is blocked (401)
        st, _, _ = self._call(f"/admin/evidence/{SHA_A}")
        self.assertEqual(st, 401)
        st, _, _ = self._call(f"/admin/evidence/{SHA_A}/before-home.png")
        self.assertEqual(st, 401)
        # X-Evidence-Key cannot open admin viewer or analytics
        st, _, _ = self._call(f"/admin/evidence/{SHA_A}", headers={"X-Evidence-Key": KEY})
        self.assertEqual(st, 401)
        st, _, _ = self._call("/api/analytics/overview", headers={"X-Evidence-Key": KEY})
        self.assertEqual(st, 401)

        # Signed-in admin gets HTML viewer and raw PNG
        st, headers, body = self._call(f"/admin/evidence/{SHA_A}", headers={"Cookie": self.admin_cookie})
        self.assertEqual(st, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("Check home screen", body.decode("utf-8"))
        self.assertIn(f"/admin/evidence/{SHA_A}/before-home.png", body.decode("utf-8"))

        st, headers, png_body = self._call(
            f"/admin/evidence/{SHA_A}/before-home.png", headers={"Cookie": self.admin_cookie}
        )
        self.assertEqual(st, 200)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertEqual(png_body, VALID_PNG)

        # Missing SHA / screen returns 404 for signed-in admin
        self.assertEqual(self._call(f"/admin/evidence/{SHA_B}", headers={"Cookie": self.admin_cookie})[0], 404)
        self.assertEqual(
            self._call(f"/admin/evidence/{SHA_A}/missing.png", headers={"Cookie": self.admin_cookie})[0], 404
        )

    def test_key_gating_and_staging_guards(self):
        # Unset or <32 chars -> 404
        for val in ("", "too-short-key"):
            with patch.dict(os.environ, {"STAGING_EVIDENCE_KEY": val}):
                st, _, _ = self._call(
                    f"/api/staging-evidence/{SHA_A}",
                    method="POST",
                    headers={"X-Evidence-Key": val},
                    data={"status": "pass"},
                )
                self.assertEqual(st, 404)
                st_png, _, _ = self._call(
                    f"/api/staging-evidence/{SHA_A}/screen/a.png",
                    method="POST",
                    headers={"X-Evidence-Key": val},
                    data=VALID_PNG,
                )
                self.assertEqual(st_png, 404)

        # Missing or wrong key -> 401
        for hdrs in ({}, {"X-Evidence-Key": ""}, {"X-Evidence-Key": KEY[:-1]}, {"Authorization": f"Bearer {KEY}"}):
            st, _, _ = self._call(f"/api/staging-evidence/{SHA_A}", method="POST", headers=hdrs, data={"status": "pass"})
            self.assertEqual(st, 401, hdrs)

        # Staging returns 404 for POST ingestion and 302 redirect to Production for GET /admin/evidence/*
        with patch.dict(os.environ, {"APP_ENV": "staging"}):
            st_post, _, _ = self._call(
                f"/api/staging-evidence/{SHA_A}",
                method="POST",
                headers={"X-Evidence-Key": KEY},
                data={"status": "pass"},
            )
            self.assertEqual(st_post, 404)
            st_png, _, _ = self._call(
                f"/api/staging-evidence/{SHA_A}/screen/a.png",
                method="POST",
                headers={"X-Evidence-Key": KEY},
                data=VALID_PNG,
            )
            self.assertEqual(st_png, 404)

            st_get, hdrs, _ = self._call(f"/admin/evidence/{SHA_A}")
            self.assertEqual(st_get, 302)
            self.assertEqual(hdrs.get("Location"), f"{app_mod.PRODUCTION_URL}/admin/evidence/{SHA_A}")

            st_get_png, hdrs_png, _ = self._call(f"/admin/evidence/{SHA_A}/shot.png")
            self.assertEqual(st_get_png, 302)
            self.assertEqual(hdrs_png.get("Location"), f"{app_mod.PRODUCTION_URL}/admin/evidence/{SHA_A}/shot.png")

    def test_invalid_inputs_and_size_limit_responses(self):
        # Invalid SHA
        st, _, _ = self._call(
            "/api/staging-evidence/not-a-sha",
            method="POST",
            headers={"X-Evidence-Key": KEY},
            data={"status": "pass"},
        )
        self.assertEqual(st, 400)

        # Invalid PNG payload
        st, _, _ = self._call(
            f"/api/staging-evidence/{SHA_A}/screen/shot.png",
            method="POST",
            headers={"X-Evidence-Key": KEY, "Content-Type": "image/png"},
            data=b"not a valid png file at all",
        )
        self.assertEqual(st, 400)

        # Oversized PNG (> 4 MB) -> 413 rejected before reading full payload
        host, port_s = self.base.replace("http://", "").split(":")
        conn = http.client.HTTPConnection(host, int(port_s), timeout=5)
        try:
            conn.putrequest("POST", f"/api/staging-evidence/{SHA_A}/screen/huge.png")
            conn.putheader("Host", f"{host}:{port_s}")
            conn.putheader("User-Agent", "Mozilla/5.0")
            conn.putheader("X-Evidence-Key", KEY)
            conn.putheader("Content-Type", "image/png")
            conn.putheader("Content-Length", str(MAX_SCREEN_BYTES + 1))
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 413)
            resp.read()
        finally:
            conn.close()

    def test_wrong_key_attempts_are_rate_limited(self):
        statuses = [
            self._call(
                f"/api/staging-evidence/{SHA_A}",
                method="POST",
                headers={"X-Evidence-Key": "wrong"},
                data={"status": "pass"},
            )[0]
            for _ in range(11)
        ]
        self.assertEqual(statuses, [401] * 10 + [429])

    def test_analytics_payload_exposes_staging_evidence_url(self):
        fake_staging = {"gitSha": SHA_A, "reachable": True, "url": app_mod.STAGING_URL}
        with (
            patch.object(app_mod, "get_staging_version", return_value=fake_staging),
            patch.object(app_mod.feedback_service, "list_open_issues", return_value={"issues": [], "githubOk": True, "repo": "o/r"}),
            patch.object(app_mod.feedback_service, "list_closed_issues", return_value={"issues": [], "rejectedIssues": [], "githubOk": True, "repo": "o/r"}),
            patch.object(app_mod.feedback_service, "list_open_pull_requests", return_value={"pullRequests": []}),
            patch.object(app_mod.feedback_service, "list_merged_pull_requests", return_value={"pullRequests": []}),
            patch.object(app_mod.feedback_service, "list_release_runs", return_value=[]),
            patch.object(app_mod.feedback_service, "list_staging_checks", return_value={}),
            patch.object(app_mod, "build_admin_access_payload", return_value={"admins": [], "pendingInvites": [], "staleApprovers": [], "repo": "o/r"}),
        ):
            self.store.set_staging_report_url("https://legacy.example/report")
            before = app_mod.build_admin_analytics_payload(days=7)
            self.assertEqual(before["deployment"]["stagingEvidenceUrl"], "")
            self.assertEqual(before["deployment"]["stagingReportUrl"], "https://legacy.example/report")

            self.evidence.save_report(SHA_A, {"status": "pass"})
            after = app_mod.build_admin_analytics_payload(days=7)
            self.assertEqual(after["deployment"]["stagingEvidenceUrl"], f"/admin/evidence/{SHA_A}")
            self.assertEqual(after["deployment"]["stagingReportUrl"], "https://legacy.example/report")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_admin_ui_prefers_staging_evidence_url_over_report_url(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const vm = require("node:vm");
            const source = require("node:fs").readFileSync(process.argv[1], "utf8");
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            async function render(deployment) {
              const container = {};
              const pr = {
                number: 1, title: "Change", url: "pr", live: false, onStaging: true, linkedIssueNumbers: [11],
                release: { state: "ready", url: "release-run" },
              };
              const overview = {
                deployment: {
                  stagingGitSha: "b".repeat(40), stagingReachable: true, approvalUrl: "all-runs",
                  stagingReportUrl: "https://legacy.example/page",
                  stagingChecks: { 11: { result: "pass", url: "comment", text: "ok" } },
                  mergedPrs: [pr], ...deployment,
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

            (async () => {
              const builtIn = await render({ stagingEvidenceUrl: "/admin/evidence/" + "b".repeat(40) });
              assert.ok(builtIn.includes('href="/admin/evidence/' + "b".repeat(40) + '"'));
              assert.ok(!builtIn.includes('href="https://legacy.example/page"'));

              const fallback = await render({ stagingEvidenceUrl: "" });
              assert.ok(fallback.includes('href="https://legacy.example/page"'));
            })().catch(err => { console.error(err); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
