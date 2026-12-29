"""Unit tests for Issue #192: Privacy-safe device, TV screen, retention, peak-hour & connection insights."""

import io
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server import insights as insights_mod
from server.store import STATS_RETENTION_DAYS, ArcadeStore
from tests.frontend import PUBLIC


class TestInsightsNormalization(unittest.TestCase):
    def test_device_and_tv_classification_discards_raw_ua(self):
        cases = [
            ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1", "", "ios"),
            ("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 CriOS/122.0", "", "ios"),
            ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/123.0.0.0 Mobile Safari/537.36", "", "android"),
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36", "", "desktop"),
            ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Edg/123.0.0.0", "", "desktop"),
            ("Mozilla/5.0 (SMART-TV; Linux; Tizen 6.5) AppleWebKit/537.36", "", "tv"),
            ("Mozilla/5.0 (Web0S; Linux/SmartTV) AppleWebKit/537.36", "", "tv"),
            ("Mozilla/5.0 (Linux; Android 11; AFTMM Build/NS6281) AppleWebKit/537.36", "", "tv"),
            ("Mozilla/5.0 (Linux; Android 12; Chromecast) CrKey/1.56", "", "tv"),
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/123.0", "tv", "tv"),
            ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)", "host_display", "tv"),
        ]
        for ua, vm, expected in cases:
            self.assertEqual(insights_mod.classify_device_bucket(ua, vm), expected, (ua, vm))

    def test_bot_and_automation_detection(self):
        # One single robot regex pattern shared across the whole app
        self.assertEqual(app_mod._AUTOMATED_AGENT.pattern, insights_mod.AUTOMATED_AGENT_RE.pattern)
        self.assertEqual(app_mod._AUTOMATED_AGENT.flags, insights_mod.AUTOMATED_AGENT_RE.flags)

        bot_uas = [
            "",
            "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/123.0.0.0 Safari/537.36",
            "ChillingWithChai-GameplayValidator/1.0",
            "curl/8.4.0",
            "python-requests/2.31.0",
            "Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.0)",
            "Twitterbot/1.0",
            "Playwright/1.42",
            "GoogleHC/1.0",
            "kube-probe/1.30",
            "Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)",
            "Mozilla/5.0 (compatible; YandexImages/3.0; +http://yandex.com/bots)",
            "Mozilla/5.0 (compatible; YandexMetrika/2.0; +http://yandex.com/bots)",
            "Mozilla/5.0 (compatible; YandexDirect/3.0; +http://yandex.com/bots)",
        ]
        for ua in bot_uas:
            self.assertTrue(insights_mod.is_bot_or_automated(ua), ua)

        cubot_ua = "Mozilla/5.0 (Linux; Android 13; CUBOT P80) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
        human_uas = [
            "Mozilla/5.0",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1",
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/123.0.0.0 Mobile Safari/537.36",
            cubot_ua,
            "Mozilla/5.0 (Linux; Android 13; Cubot Note 50) Chrome/120.0",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 YaBrowser/24.4.0.123 Mobile Safari/537.36",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) YandexSearch/24.4 Mobile/15E148 Safari/604.1",
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Yandex/24.4 Mobile Safari/537.36",
        ]
        for ua in human_uas:
            self.assertFalse(insights_mod.is_bot_or_automated(ua), ua)

        # Cubot Android phone is classified as Android, not a bot
        self.assertEqual(insights_mod.classify_device_bucket(cubot_ua), "android")

        self.assertTrue(insights_mod.is_bot_or_automated("Mozilla/5.0", headers={"X-Chai-Automation": "1"}))
        self.assertTrue(insights_mod.is_bot_or_automated("Mozilla/5.0", body={"testRoom": True}))
        self.assertTrue(insights_mod.is_bot_or_automated("Mozilla/5.0", body={"isPreview": True}))

    def test_language_normalization(self):
        self.assertEqual(insights_mod.normalize_language("en-us"), "en-US")
        self.assertEqual(insights_mod.normalize_language("en_IN"), "en-IN")
        self.assertEqual(insights_mod.normalize_language("te"), "te")
        self.assertEqual(insights_mod.normalize_language("hi"), "hi")
        self.assertEqual(insights_mod.normalize_language("zh-Hans-CN"), "zh-CN")
        self.assertEqual(insights_mod.normalize_language("", "te-IN,te;q=0.9,en;q=0.8"), "te-IN")
        self.assertEqual(insights_mod.normalize_language("<script>alert(1)</script>"), "")
        self.assertEqual(insights_mod.normalize_language(""), "")

    def test_timezone_region_mapping(self):
        self.assertEqual(insights_mod.normalize_timezone_region("America/Los_Angeles"), "North America")
        self.assertEqual(insights_mod.normalize_timezone_region("America/Toronto"), "North America")
        self.assertEqual(insights_mod.normalize_timezone_region("Pacific/Honolulu"), "North America")
        self.assertEqual(insights_mod.normalize_timezone_region("America/Sao_Paulo"), "Latin America")
        self.assertEqual(insights_mod.normalize_timezone_region("Asia/Kolkata"), "India / South Asia")
        self.assertEqual(insights_mod.normalize_timezone_region("Europe/London"), "Europe")
        self.assertEqual(insights_mod.normalize_timezone_region("Asia/Dubai"), "Middle East & Africa")
        self.assertEqual(insights_mod.normalize_timezone_region("Africa/Nairobi"), "Middle East & Africa")
        self.assertEqual(insights_mod.normalize_timezone_region("Asia/Tokyo"), "East & SE Asia")
        self.assertEqual(insights_mod.normalize_timezone_region("Australia/Sydney"), "Oceania")
        self.assertEqual(insights_mod.normalize_timezone_region("UTC"), "UTC")
        self.assertEqual(insights_mod.normalize_timezone_region("Mars/Olympus_Mons"), "Other")
        self.assertEqual(insights_mod.normalize_timezone_region(""), "")

    def test_landing_path_strips_room_codes_and_query_strings(self):
        self.assertEqual(insights_mod.normalize_landing_path("/"), "/")
        self.assertEqual(insights_mod.normalize_landing_path("/?room=WXYZ&utm_source=wa"), "/")
        self.assertEqual(insights_mod.normalize_landing_path("/daily?utm_source=daily&secret=1"), "/daily")
        self.assertEqual(insights_mod.normalize_landing_path("/play/WXYZ?token=abc"), "/play")
        self.assertEqual(insights_mod.normalize_landing_path("/room/ABCD?name=Alice"), "/play")
        self.assertEqual(insights_mod.normalize_landing_path("/join/EFGH?utm=x"), "/play")
        self.assertEqual(insights_mod.normalize_landing_path("/tv"), "/play")
        self.assertEqual(insights_mod.normalize_landing_path("/host"), "/play")
        self.assertEqual(insights_mod.normalize_landing_path("/game/starshot?ref=123"), "/game/starshot")
        self.assertEqual(insights_mod.normalize_landing_path("/games/shooting-stars?utm=x"), "/game/shooting-stars")
        # Real occasion and site pages must NOT fall through to Other
        self.assertEqual(insights_mod.normalize_landing_path("/holiday-party-games?utm=x"), "/holiday-party-games")
        self.assertEqual(insights_mod.normalize_landing_path("/family-game-night/"), "/family-game-night")
        self.assertEqual(insights_mod.normalize_landing_path("/indian-family-party-games"), "/indian-family-party-games")
        self.assertEqual(insights_mod.normalize_landing_path("/sankranti-games"), "/sankranti-games")
        self.assertEqual(insights_mod.normalize_landing_path("/feedback"), "/feedback")
        self.assertEqual(insights_mod.normalize_landing_path("/bugs"), "/feedback")
        self.assertEqual(insights_mod.normalize_landing_path("/privacy"), "/privacy")
        self.assertEqual(insights_mod.normalize_landing_path("/about"), "/about")
        self.assertEqual(insights_mod.normalize_landing_path("/how-to-play"), "/how-to-play")
        # Unknown slugs or room codes under /game/ must map to Other
        self.assertEqual(insights_mod.normalize_landing_path("/game/WXYZ"), "Other")
        self.assertEqual(insights_mod.normalize_landing_path("/admin?secret=yes"), "Other")
        self.assertEqual(insights_mod.normalize_landing_path("/private/email@example.com"), "Other")


class TestInsightsStoreAggregation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "arcade.json"
        self.store = ArcadeStore(self.path)

    def test_small_language_and_tz_buckets_rolled_into_other_without_per_device_maps(self):
        today = date(2026, 12, 27)
        # 5 distinct devices for en-IN / India / South Asia -> kept distinct
        for i in range(5):
            self.store.record_insight_visit(
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)",
                language="en-IN",
                time_zone="Asia/Kolkata",
                landing_path="/",
                device_id=f"device-india-{i:04d}",
                today=today,
            )
        # 4 distinct devices for fr-FR / Oceania (even with 3 visits each -> counted ONCE per device per day = 4 < 5) -> rolled into Other
        for i in range(4):
            for _ in range(3):
                self.store.record_insight_visit(
                    user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8)",
                    language="fr-FR",
                    time_zone="Australia/Sydney",
                    landing_path="/daily",
                    device_id=f"device-small-{i:04d}",
                    today=today,
                )

        # Verify pure daily counters ONLY on disk — NO per-device language or timezone maps!
        disk_text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("langDevices", disk_text)
        self.assertNotIn("tzDevices", disk_text)
        day_bucket = self.store.data["growthAnalytics"]["dailyInsights"][today.isoformat()]
        self.assertEqual(day_bucket["languages"], {"en-IN": 5, "fr-FR": 4})
        self.assertEqual(day_bucket["tzRegions"], {"India / South Asia": 5, "Oceania": 4})

        ins = self.store.get_insights_analytics(days=30, today=today)["last30d"]
        lang_map = {b["label"]: b for b in ins["languages"]["buckets"]}
        tz_map = {b["label"]: b for b in ins["timeZoneRegions"]["buckets"]}

        self.assertIn("en-IN", lang_map)
        self.assertEqual(lang_map["en-IN"]["count"], 5)
        self.assertNotIn("fr-FR", lang_map)
        self.assertIn("Other", lang_map)
        self.assertEqual(lang_map["Other"]["count"], 4)

        self.assertIn("India / South Asia", tz_map)
        self.assertEqual(tz_map["India / South Asia"]["count"], 5)
        self.assertNotIn("Oceania", tz_map)
        self.assertIn("Other", tz_map)
        self.assertEqual(tz_map["Other"]["count"], 4)

    def test_single_browser_over_multiple_days_stays_in_other(self):
        today = date(2026, 12, 27)
        # One single browser visiting on 6 different days -> 1 per day (< 5 each day) must stay in "Other"
        for offset in range(6):
            visit_day = today - timedelta(days=offset)
            self.store.record_insight_visit(
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)",
                language="ja-JP",
                time_zone="Asia/Tokyo",
                landing_path="/",
                device_id="solo-repeat-browser-01",
                today=visit_day,
            )
        # 4 distinct browsers visiting on 2 days -> 4 per day (< 5 each day) must also stay in "Other"
        for offset in (0, 1):
            visit_day = today - timedelta(days=offset)
            for i in range(4):
                self.store.record_insight_visit(
                    user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8)",
                    language="fr-FR",
                    time_zone="Australia/Sydney",
                    landing_path="/",
                    device_id=f"small-cohort-dev-{i:02d}",
                    today=visit_day,
                )
        # 5 distinct browsers on day 0 (named), plus 2 browsers on day 1 (below 5 on day 1 -> rolled into Other)
        for i in range(5):
            self.store.record_insight_visit(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                language="en-IN",
                time_zone="Asia/Kolkata",
                landing_path="/",
                device_id=f"india-day0-{i:02d}",
                today=today,
            )
        for i in range(2):
            self.store.record_insight_visit(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
                language="en-IN",
                time_zone="Asia/Kolkata",
                landing_path="/",
                device_id=f"india-day1-{i:02d}",
                today=today - timedelta(days=1),
            )

        ins = self.store.get_insights_analytics(days=30, today=today)
        for window_key in ("last7d", "last30d"):
            win = ins[window_key]
            lang_map = {b["label"]: b for b in win["languages"]["buckets"]}
            tz_map = {b["label"]: b for b in win["timeZoneRegions"]["buckets"]}
            self.assertNotIn("ja-JP", lang_map)
            self.assertNotIn("fr-FR", lang_map)
            self.assertNotIn("East & SE Asia", tz_map)
            self.assertNotIn("Oceania", tz_map)
            self.assertEqual(lang_map["en-IN"]["count"], 5)
            self.assertEqual(tz_map["India / South Asia"]["count"], 5)
            # 6 (ja-JP) + 8 (fr-FR) + 2 (en-IN quiet day) = 16 rolled into Other
            self.assertEqual(lang_map["Other"]["count"], 16)
            self.assertEqual(tz_map["Other"]["count"], 16)

    def test_daily_challenge_funnel_percentages_capped_at_100_at_window_edge(self):
        today = date(2026, 12, 27)
        just_before_7d = today - timedelta(days=7)
        first_day_in_7d = today - timedelta(days=6)

        # Two starts happen just before the 7d window; completions and multiplayer transitions land inside 7d
        self.store.record_daily_challenge_event("daily_start", today=just_before_7d)
        self.store.record_daily_challenge_event("daily_start", today=just_before_7d)
        self.store.record_daily_challenge_event("daily_start", today=first_day_in_7d)
        self.store.record_daily_challenge_event("daily_complete", today=first_day_in_7d)
        self.store.record_daily_challenge_event("daily_complete", today=first_day_in_7d)
        self.store.record_daily_challenge_event("daily_to_multiplayer", today=first_day_in_7d)
        self.store.record_daily_challenge_event("daily_to_multiplayer", today=first_day_in_7d)
        self.store.record_daily_challenge_event("daily_to_multiplayer", today=first_day_in_7d)

        dc7 = self.store.get_insights_analytics(days=30, today=today)["last7d"]["dailyChallenge"]
        self.assertEqual(dc7["started"], 1)
        self.assertEqual(dc7["completed"], 2)
        self.assertEqual(dc7["toMultiplayer"], 3)
        self.assertEqual(dc7["completionRatePct"], 100.0)
        self.assertEqual(dc7["toMultiplayerFromStartedPct"], 100.0)
        self.assertEqual(dc7["toMultiplayerFromCompletedPct"], 100.0)

    def test_returning_devices_and_repeat_hosts_strictly_scoped_to_7d_and_30d_windows(self):
        today = date(2026, 12, 27)
        day_minus_20 = today - timedelta(days=20)
        day_minus_2 = today - timedelta(days=2)

        # Device A: active 20 days ago and today -> 1 day in last 7d (NOT returning in 7d), 2 days in last 30d (returning in 30d)
        self.store.record_device("device-alpha-0001", today=day_minus_20)
        self.store.record_device("device-alpha-0001", today=today)
        # Device B: active 2 days ago and today -> returning in BOTH 7d and 30d
        self.store.record_device("device-beta-0002", today=day_minus_2)
        self.store.record_device("device-beta-0002", today=today)
        # Device C: active only today -> new in both 7d and 30d
        self.store.record_device("device-gamma-0003", today=today)
        # Device D: active only 20 days ago -> only in 30d as new
        self.store.record_device("device-delta-0004", today=day_minus_20)

        # Host H1: hosts 20 days ago and today -> NOT repeat host in 7d, IS repeat host in 30d
        self.store.record_insight_room_start(
            host_id="host-old-repeat-01",
            now_utc=datetime(day_minus_20.year, day_minus_20.month, day_minus_20.day, 19, 0, tzinfo=timezone.utc),
        )
        self.store.record_insight_room_start(
            host_id="host-old-repeat-01",
            now_utc=datetime(today.year, today.month, today.day, 21, 0, tzinfo=timezone.utc),
        )
        # Host H2: hosts 2 days ago and today -> repeat host in BOTH 7d and 30d
        self.store.record_insight_room_start(
            host_id="host-recent-rep-02",
            now_utc=datetime(day_minus_2.year, day_minus_2.month, day_minus_2.day, 20, 0, tzinfo=timezone.utc),
        )
        self.store.record_insight_room_start(
            host_id="host-recent-rep-02",
            now_utc=datetime(today.year, today.month, today.day, 21, 30, tzinfo=timezone.utc),
        )
        # Host H3: hosts twice on the same day only -> NOT a repeat host in either window
        self.store.record_insight_room_start(
            host_id="host-single-0003",
            now_utc=datetime(today.year, today.month, today.day, 22, 0, tzinfo=timezone.utc),
        )
        self.store.record_insight_room_start(
            host_id="host-single-0003",
            now_utc=datetime(today.year, today.month, today.day, 22, 30, tzinfo=timezone.utc),
        )

        ins = self.store.get_insights_analytics(days=30, today=today)
        r7 = ins["last7d"]["retention"]
        r30 = ins["last30d"]["retention"]

        # 7d window has A, B, C + H1, H2, H3 = 6 unique devices (H1/H2/H3 also registered in dailyDevices)
        # Only B and H2 were active on 2+ days WITHIN the last 7d!
        self.assertEqual(r7["uniqueDevices"], 6)
        self.assertEqual(r7["returningDevices"], 2)
        self.assertEqual(r7["newDevices"], 4)
        self.assertEqual(r7["returningDevicePct"], 33.3)

        # 30d window adds D (7 unique), and A + H1 are now returning too (4 returning: A, B, H1, H2)
        self.assertEqual(r30["uniqueDevices"], 7)
        self.assertEqual(r30["returningDevices"], 4)
        self.assertEqual(r30["returningDevicePct"], 57.1)

        # Hosts in 7d: H1 (1 day), H2 (2 days), H3 (1 day) -> 1 of 3 repeat hosts
        self.assertEqual(r7["uniqueHosts"], 3)
        self.assertEqual(r7["repeatHosts"], 1)
        self.assertEqual(r7["repeatHostPct"], 33.3)

        # Hosts in 30d: H1 (2 days), H2 (2 days), H3 (1 day) -> 2 of 3 repeat hosts
        self.assertEqual(r30["uniqueHosts"], 3)
        self.assertEqual(r30["repeatHosts"], 2)
        self.assertEqual(r30["repeatHostPct"], 66.7)

        # Peak play hours in 7d: today (Sunday, weekday=6) has 2 rooms at hour 21 and 2 at hour 22
        peak = ins["last7d"]["peakPlayHours"]
        self.assertEqual(peak["totalRooms"], 5)
        self.assertEqual(peak["peak"], {"day": "Sun", "dayIndex": 6, "hour": 21, "count": 2})

    def test_daily_challenge_funnel_never_exceeds_100_percent(self):
        today = date(2026, 12, 27)
        now = datetime(today.year, today.month, today.day, 18, 0, tzinfo=timezone.utc)
        # Creating a room with from_daily=True when nobody started Daily Challenge must NOT inflate toMultiplayer
        self.store.record_insight_room_start(host_id="daily-skipper-01", from_daily=True, now_utc=now)
        dc = self.store.get_insights_analytics(days=30, today=today)["last30d"]["dailyChallenge"]
        self.assertEqual(dc["started"], 0)
        self.assertEqual(dc["toMultiplayer"], 0)
        self.assertIsNone(dc["toMultiplayerFromStartedPct"])

        # After 1 real daily_start, only 1 toMultiplayer can be counted (<= 100%)
        self.store.record_daily_challenge_event("daily_start", today=today)
        self.store.record_insight_room_start(host_id="daily-player-01", from_daily=True, now_utc=now)
        self.store.record_insight_room_start(host_id="daily-player-01", from_daily=True, now_utc=now)
        dc2 = self.store.get_insights_analytics(days=30, today=today)["last30d"]["dailyChallenge"]
        self.assertEqual(dc2["started"], 1)
        self.assertEqual(dc2["toMultiplayer"], 1)
        self.assertEqual(dc2["toMultiplayerFromStartedPct"], 100.0)

    def test_zero_denominators_and_retention_window_pruning(self):
        today = date(2026, 12, 27)
        empty = self.store.get_insights_analytics(days=30, today=today)["last30d"]
        self.assertIsNone(empty["retention"]["returningDevicePct"])
        self.assertIsNone(empty["retention"]["repeatHostPct"])
        self.assertIsNone(empty["sse"]["reconnectRatePerRoom"])
        self.assertIsNone(empty["dailyChallenge"]["completionRatePct"])
        self.assertIsNone(empty["peakPlayHours"]["peak"])

        # Write a record older than STATS_RETENTION_DAYS, then write today -> old day pruned
        old_day = today - timedelta(days=STATS_RETENTION_DAYS + 5)
        self.store.record_insight_visit(landing_path="/daily", device_id="device-old-1234", today=old_day)
        self.store.record_insight_visit(landing_path="/", device_id="device-new-1234", today=today)
        daily_insights = self.store.data["growthAnalytics"]["dailyInsights"]
        self.assertNotIn(old_day.isoformat(), daily_insights)
        self.assertIn(today.isoformat(), daily_insights)


class TestInsightsEndpointsAndPrivacy(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store_path = Path(self._tmp.name) / "arcade.json"
        self.test_store = ArcadeStore(self.store_path)
        self._orig_store = app_mod.store
        self._orig_invite = app_mod.ADMIN_INVITE_CODE
        self._orig_google_id = app_mod.GOOGLE_CLIENT_ID
        self._orig_limiter = app_mod.rate_limiter
        app_mod.store = self.test_store
        app_mod.rate_limiter = type(self._orig_limiter)()
        app_mod.ADMIN_INVITE_CODE = "CHAI-INSIGHTS-192"
        app_mod.GOOGLE_CLIENT_ID = ""
        with app_mod.state_lock:
            app_mod.sse_seen_clients.clear()
            app_mod.sse_handoff_consumed.clear()

    def tearDown(self):
        app_mod.store = self._orig_store
        app_mod.rate_limiter = self._orig_limiter
        app_mod.ADMIN_INVITE_CODE = self._orig_invite
        app_mod.GOOGLE_CLIENT_ID = self._orig_google_id

    def _invoke(self, method: str, path: str, body=None, headers=None, client_ip: str = "127.0.0.1"):
        h = app_mod.GreatMindsHandler.__new__(app_mod.GreatMindsHandler)
        h.path = path
        h.headers = {
            "Host": "localhost:3000",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/123.0.0.0",
        }
        if headers:
            h.headers.update(headers)
        h.client_address = (client_ip, 54321)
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

    def test_admin_auth_required_for_overview_insights(self):
        st, _, _ = self._invoke("GET", "/api/analytics/overview?days=30")
        self.assertEqual(st, 401)

        st_l, raw_l, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-INSIGHTS-192"})
        self.assertEqual(st_l, 200)
        token = json.loads(raw_l)["token"]

        st_o, raw_o, _ = self._invoke(
            "GET",
            "/api/analytics/overview?days=30",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(st_o, 200)
        payload = json.loads(raw_o)
        self.assertIn("insights", payload)
        self.assertIn("last7d", payload["insights"])
        self.assertIn("last30d", payload["insights"])

    def test_end_to_end_tracking_bot_exclusion_and_zero_pii_persistence(self):
        secret_ua_canary = "UniqueSecretBrowserToken999"
        secret_ip = "203.0.113.77"
        secret_client = "client-secret-uuid-999"
        secret_query = "secretToken=abc123&email=player@example.com"

        # 1. Bot & automated visits/events/rooms must be completely excluded
        self._invoke(
            "POST",
            "/api/track",
            body={"event": "visit", "visitorId": "bot-device-12345", "landingPath": "/daily", "language": "en-US", "timeZone": "America/New_York"},
            headers={"User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)"},
        )
        self._invoke(
            "POST",
            "/api/track",
            body={"event": "daily_start"},
            headers={"User-Agent": "HeadlessChrome/123.0"},
        )
        self._invoke(
            "POST",
            "/api/track",
            body={"event": "visit", "visitorId": "auto-device-12345", "landingPath": "/"},
            headers={"X-Chai-Automation": "1"},
        )
        st_tr, raw_tr, _ = self._invoke(
            "POST",
            "/api/action",
            body={"type": "create_room", "clientId": "test-host-12345", "gameId": "great-minds", "testRoom": True, "fromDaily": True},
            headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)"},
        )
        self.assertEqual(st_tr, 200)
        test_code = json.loads(raw_tr)["code"]
        self.addCleanup(app_mod.rooms.pop, test_code, None)

        # Join the test room -> also excluded
        self._invoke(
            "POST",
            "/api/action",
            body={"type": "join_room", "code": test_code, "clientId": "test-player-12345", "name": "Tester"},
            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8)"},
        )

        # Verify everything above produced ZERO insights counters
        empty_ins = self.test_store.get_insights_analytics(days=30)["last30d"]
        self.assertEqual(empty_ins["deviceMix"]["totalEvents"], 0)
        self.assertEqual(empty_ins["landingPaths"]["totalVisits"], 0)
        self.assertEqual(empty_ins["dailyChallenge"]["started"], 0)
        self.assertEqual(empty_ins["dailyChallenge"]["toMultiplayer"], 0)
        self.assertEqual(empty_ins["peakPlayHours"]["totalRooms"], 0)

        # 2. Real human visit with canary strings in UA, IP, clientId, query string, timezone
        st_v, _, _ = self._invoke(
            "POST",
            "/api/track",
            body={
                "event": "visit",
                "visitorId": secret_client,
                "landingPath": f"/game/starshot?{secret_query}",
                "language": "en-US",
                "timeZone": "America/Los_Angeles",
            },
            headers={
                "User-Agent": f"Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) {secret_ua_canary}",
                "X-Forwarded-For": secret_ip,
            },
            client_ip=secret_ip,
        )
        self.assertEqual(st_v, 200)

        # Daily Challenge funnel: start -> complete -> multiplayer room
        self.assertEqual(self._invoke("POST", "/api/track", body={"event": "daily_start"})[0], 200)
        self.assertEqual(self._invoke("POST", "/api/track", body={"event": "daily_complete"})[0], 200)

        st_cr, raw_cr, _ = self._invoke(
            "POST",
            "/api/action",
            body={
                "type": "create_room",
                "clientId": secret_client,
                "gameId": "starshot",
                "viewMode": "tv",
                "fromDaily": True,
                "language": "en-US",
                "timeZone": "America/Los_Angeles",
            },
            headers={
                "User-Agent": f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) {secret_ua_canary}",
                "X-Forwarded-For": secret_ip,
            },
            client_ip=secret_ip,
        )
        self.assertEqual(st_cr, 200)
        real_code = json.loads(raw_cr)["code"]
        self.addCleanup(app_mod.rooms.pop, real_code, None)

        # Android player joins & TV display joins
        self._invoke(
            "POST",
            "/api/action",
            body={"type": "join_room", "code": real_code, "clientId": "android-player-0001", "name": "Asha"},
            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/123.0"},
        )
        self._invoke(
            "POST",
            "/api/action",
            body={"type": "join_room", "code": real_code, "clientId": "tv-screen-0001", "asDisplay": True},
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
        )

        # Login as admin and inspect overview payload + raw arcade.json on disk
        _, login_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-INSIGHTS-192"})
        token = json.loads(login_raw)["token"]
        st_ov, raw_ov, _ = self._invoke(
            "GET",
            "/api/analytics/overview?days=30",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(st_ov, 200)
        overview = json.loads(raw_ov)
        ins30 = overview["insights"]["last30d"]

        dev_by_key = {b["key"]: b for b in ins30["deviceMix"]["buckets"]}
        self.assertEqual(dev_by_key["ios"]["visits"], 1)
        self.assertEqual(dev_by_key["android"]["joins"], 1)
        self.assertEqual(dev_by_key["tv"]["joins"], 2)  # host TV create_room + asDisplay join_room

        self.assertEqual(ins30["landingPaths"]["rows"], [{"path": "/game/starshot", "visits": 1, "sharePct": 100.0}])
        self.assertEqual(ins30["dailyChallenge"]["started"], 1)
        self.assertEqual(ins30["dailyChallenge"]["completed"], 1)
        self.assertEqual(ins30["dailyChallenge"]["toMultiplayer"], 1)
        self.assertEqual(ins30["dailyChallenge"]["completionRatePct"], 100.0)
        self.assertEqual(ins30["peakPlayHours"]["totalRooms"], 1)

        # Verify ZERO PII, raw UA, IP, room code, query string, or raw timezone in arcade.json & insights API payload
        disk_text = self.store_path.read_text(encoding="utf-8")
        insights_json = json.dumps(overview["insights"])
        for forbidden in (
            secret_ua_canary,
            secret_ip,
            secret_client,
            secret_query,
            "player@example.com",
            "America/Los_Angeles",
            real_code,
            test_code,
        ):
            self.assertNotIn(forbidden, disk_text, f"Found forbidden value {forbidden!r} in arcade.json")
            self.assertNotIn(forbidden, insights_json, f"Found forbidden value {forbidden!r} in insights API")

    def test_cubot_phone_desktop_host_and_repeat_join_dedup(self):
        cubot_ua = "Mozilla/5.0 (Linux; Android 13; CUBOT P80) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
        desktop_ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36"

        # 1. Cubot phone visit & room creation must NOT be excluded as a bot and counts as Android
        st_v, _, _ = self._invoke(
            "POST",
            "/api/track",
            body={"event": "visit", "visitorId": "cubot-device-0001", "landingPath": "/holiday-party-games", "language": "en-US", "timeZone": "America/New_York"},
            headers={"User-Agent": cubot_ua},
        )
        self.assertEqual(st_v, 200)

        # 2. Normal desktop host (no TV viewMode) must count as Desktop, NOT TV
        st_cr, raw_cr, _ = self._invoke(
            "POST",
            "/api/action",
            body={"type": "create_room", "clientId": "desktop-host-0001", "gameId": "great-minds", "viewMode": ""},
            headers={"User-Agent": desktop_ua},
        )
        self.assertEqual(st_cr, 200)
        code = json.loads(raw_cr)["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)

        # Host joining their own room as a player must NOT double-count device mix
        st_jp, _, _ = self._invoke(
            "POST",
            "/api/action",
            body={"type": "join_as_player", "code": code, "clientId": "desktop-host-0001", "name": "Host"},
            headers={"User-Agent": desktop_ua},
        )
        self.assertEqual(st_jp, 200)

        # Cubot Android player joins twice (repeat join) -> must only count ONCE!
        for _ in range(2):
            st_j, _, _ = self._invoke(
                "POST",
                "/api/action",
                body={"type": "join_room", "code": code, "clientId": "cubot-device-0001", "name": "CubotPlayer"},
                headers={"User-Agent": cubot_ua},
            )
            self.assertEqual(st_j, 200)

        # TV display joins twice -> must only count ONCE as tv!
        for _ in range(2):
            st_tv, _, _ = self._invoke(
                "POST",
                "/api/action",
                body={"type": "join_room", "code": code, "clientId": "tv-display-0001", "asDisplay": True},
                headers={"User-Agent": desktop_ua},
            )
            self.assertEqual(st_tv, 200)

        # Play again (reset_game) with context must not double-count desktop joins
        st_rg, _, _ = self._invoke(
            "POST",
            "/api/action",
            body={"type": "reset_game", "code": code, "clientId": "desktop-host-0001", "language": "en-US", "timeZone": "America/New_York", "viewMode": ""},
            headers={"User-Agent": desktop_ua},
        )
        self.assertEqual(st_rg, 200)

        ins30 = self.test_store.get_insights_analytics(days=30)["last30d"]
        dev = {b["key"]: b for b in ins30["deviceMix"]["buckets"]}
        self.assertEqual(dev["android"]["visits"], 1)
        self.assertEqual(dev["android"]["joins"], 1)
        self.assertEqual(dev["desktop"]["joins"], 1)
        self.assertEqual(dev["tv"]["joins"], 1)
        self.assertEqual(ins30["landingPaths"]["rows"], [{"path": "/holiday-party-games", "visits": 1, "sharePct": 100.0}])

    def test_sse_reconnect_rate_validation_handoff_one_shot_and_test_room_exclusion(self):
        server = app_mod.ArcadeHTTPServer(("127.0.0.1", 0), app_mod.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def open_and_read_first_sse(url: str, headers=None):
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)", **(headers or {})},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                line = resp.readline().decode("utf-8")
                self.assertTrue(line.startswith("data: "))

        # Real room with host + joined player
        _, cr = app_mod.handle_action({"type": "create_room", "clientId": "sse-host-0001", "gameId": "great-minds"})
        code = cr["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "sse-player-0002", "name": "Priya"})

        # Test room (must be excluded)
        _, tr = app_mod.handle_action({"type": "create_room", "clientId": "sse-test-0001", "gameId": "great-minds", "testRoom": True})
        tcode = tr["code"]
        self.addCleanup(app_mod.rooms.pop, tcode, None)

        # 1. Initial SSE connect by host -> 1 active room, 0 reconnects
        open_and_read_first_sse(f"{base}/api/events?room={code}&clientId=sse-host-0001")
        # 2. Reconnect by host -> 1 reconnect
        open_and_read_first_sse(f"{base}/api/events?room={code}&clientId=sse-host-0001")
        # 3. Graceful Blue/Green handoff (first time) -> NOT counted as a drop reconnect
        open_and_read_first_sse(f"{base}/api/events?room={code}&clientId=sse-host-0001&handoff=1")
        # 4. Stale retry still carrying handoff=1 after handoff already consumed -> MUST count as 2nd reconnect!
        open_and_read_first_sse(f"{base}/api/events?room={code}&clientId=sse-host-0001&handoff=1")
        # 5. Explicit reconnect hint by joined player -> 3rd reconnect
        open_and_read_first_sse(f"{base}/api/events?room={code}&clientId=sse-player-0002&reconnect=1")
        # 6. Non-member clientId -> rejected with 403, NOT remembered in sse_seen_clients, and NOT counted!
        req_stranger = urllib.request.Request(
            f"{base}/api/events?room={code}&clientId=stranger-not-in-room&reconnect=1",
            headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)"},
        )
        with self.assertRaises(urllib.error.HTTPError) as stranger_err:
            urllib.request.urlopen(req_stranger, timeout=5)
        self.assertEqual(stranger_err.exception.code, 403)
        self.assertNotIn("stranger-not-in-room", app_mod.sse_seen_clients.get(code, set()))
        # 7. Oversized clientId -> rejected with 400 and NOT remembered!
        huge_id = "x" * 200
        req_huge = urllib.request.Request(
            f"{base}/api/events?room={code}&clientId={huge_id}",
            headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)"},
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx_err:
            urllib.request.urlopen(req_huge, timeout=5)
        self.assertEqual(ctx_err.exception.code, 400)
        self.assertNotIn(huge_id, app_mod.sse_seen_clients.get(code, set()))
        # 8. Bot & test room SSE -> excluded
        open_and_read_first_sse(f"{base}/api/events?room={tcode}&clientId=sse-test-0001")
        open_and_read_first_sse(f"{base}/api/events?room={tcode}&clientId=sse-test-0001")
        open_and_read_first_sse(
            f"{base}/api/events?room={code}&clientId=sse-player-0002&reconnect=1",
            headers={"User-Agent": "ChillingWithChai-GameplayValidator/1.0"},
        )

        sse = self.test_store.get_insights_analytics(days=30)["last30d"]["sse"]
        self.assertEqual(sse["rooms"], 1)
        self.assertEqual(sse["reconnects"], 3)
        self.assertEqual(sse["reconnectRatePerRoom"], 3.0)

    def test_rejoin_and_sse_membership_for_kicked_departed_and_handoff_members(self):
        import queue

        server = app_mod.ArcadeHTTPServer(("127.0.0.1", 0), app_mod.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def sse_status(code: str, cid: str) -> int:
            req = urllib.request.Request(
                f"{base}/api/events?room={code}&clientId={cid}",
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X)"},
            )
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    resp.readline()
                    return resp.status
            except urllib.error.HTTPError as err:
                return err.code

        # Setup room with host, 2 players, and a TV display
        _, cr = app_mod.handle_action({"type": "create_room", "clientId": "m-host", "gameId": "great-minds", "testRoom": True})
        code = cr["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        self.addCleanup(app_mod.subscribers.pop, code, None)
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "m-p1", "name": "Asha"})
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "m-p2", "name": "Bala"})
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "m-tv", "asDisplay": True})

        # 1. Valid host, player, and TV display can rejoin and open SSE
        for cid in ("m-host", "m-p1", "m-p2", "m-tv"):
            st, resp = app_mod.handle_action({"type": "rejoin", "code": code, "clientId": cid})
            self.assertEqual(st, 200)
            self.assertEqual(resp["type"], "state")
            self.assertEqual(sse_status(code, cid), 200)

        # 2. Non-member rejoin returns session_expired with reason not_in_room (avoiding rejoin 200 -> /api/events 403 loop)
        st_nm, resp_nm = app_mod.handle_action({"type": "rejoin", "code": code, "clientId": "m-stranger"})
        self.assertEqual(st_nm, 200)
        self.assertEqual(resp_nm, {"type": "session_expired", "reason": "not_in_room"})
        self.assertEqual(sse_status(code, "m-stranger"), 403)

        # 3. Kicked player gets session_expired (reason: not_in_room) on rejoin and 403 on /api/events
        with app_mod.state_lock:
            app_mod.rooms[code]["hostId"] = "m-host"
        st_k, _ = app_mod.handle_action({"type": "kick_player", "code": code, "clientId": "m-host", "playerId": "m-p2"})
        self.assertEqual(st_k, 200)
        st_rk, resp_rk = app_mod.handle_action({"type": "rejoin", "code": code, "clientId": "m-p2"})
        self.assertEqual(st_rk, 200)
        self.assertEqual(resp_rk, {"type": "session_expired", "reason": "not_in_room"})
        self.assertEqual(sse_status(code, "m-p2"), 403)

        # 4. Temporary host disconnect (not leave_room) transfers host to m-p1 while keeping m-host eligible to rejoin
        with app_mod.state_lock:
            room = app_mod.rooms[code]
            app_mod.subscribers[code] = [("m-p1", queue.Queue())]
            app_mod.ensure_room_host(room)
            self.assertEqual(room["hostId"], "m-p1")
            self.assertTrue(app_mod._is_room_member(room, "m-host"))
        st_rh, resp_rh = app_mod.handle_action({"type": "rejoin", "code": code, "clientId": "m-host"})
        self.assertEqual(st_rh, 200)
        self.assertEqual(resp_rh["type"], "state")
        self.assertEqual(sse_status(code, "m-host"), 200)

        # 5. Explicitly departed TV display is removed from _displayIds and cannot rejoin or open SSE
        app_mod.handle_action({"type": "leave_room", "code": code, "clientId": "m-tv"})
        with app_mod.state_lock:
            self.assertFalse(app_mod._is_room_member(app_mod.rooms[code], "m-tv"))
        self.assertEqual(
            app_mod.handle_action({"type": "rejoin", "code": code, "clientId": "m-tv"})[1],
            {"type": "session_expired", "reason": "not_in_room"},
        )
        self.assertEqual(sse_status(code, "m-tv"), 403)

        # 6. Explicitly departed host (leave_room) is NOT added to _displayIds and cannot rejoin or open SSE
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "m-p3", "name": "Cora"})
        with app_mod.state_lock:
            app_mod.subscribers[code] = [("m-p1", queue.Queue()), ("m-p3", queue.Queue())]
        app_mod.handle_action({"type": "leave_room", "code": code, "clientId": "m-p1"})
        with app_mod.state_lock:
            room = app_mod.rooms[code]
            self.assertEqual(room["hostId"], "m-p3")
            self.assertFalse(app_mod._is_room_member(room, "m-p1"))
            self.assertNotIn("m-p1", room.get("_displayIds") or [])
        self.assertEqual(
            app_mod.handle_action({"type": "rejoin", "code": code, "clientId": "m-p1"})[1],
            {"type": "session_expired", "reason": "not_in_room"},
        )
        self.assertEqual(sse_status(code, "m-p1"), 403)

        # 7. Actually ended room still returns plain session_expired without not_in_room
        st_gone, resp_gone = app_mod.handle_action({"type": "rejoin", "code": "ZZZZ", "clientId": "m-host"})
        self.assertEqual(st_gone, 200)
        self.assertEqual(resp_gone, {"type": "session_expired"})


    def test_removed_player_with_an_open_stream_never_becomes_host(self):
        import queue

        _, cr = app_mod.handle_action({"type": "create_room", "clientId": "h-host", "gameId": "great-minds", "testRoom": True})
        code = cr["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        self.addCleanup(app_mod.subscribers.pop, code, None)
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "h-p1", "name": "Asha"})
        stream = queue.Queue()
        with app_mod.state_lock:
            app_mod.subscribers[code] = [("h-p1", stream)]
            # The player held host for a while, so they are also remembered as a screen.
            app_mod.rooms[code]["_displayIds"] = ["h-p1"]
        app_mod.handle_action({"type": "kick_player", "code": code, "clientId": "h-host", "playerId": "h-p1"})

        self.assertFalse(stream.empty(), "the removed player is still told")
        with app_mod.state_lock:
            room = app_mod.rooms[code]
            app_mod.ensure_room_host(room)
            self.assertEqual(room["hostId"], "h-host")
            self.assertFalse(app_mod._is_room_member(room, "h-p1"))

        # Joining again on the same screen, they get the next update on the stream that stayed open.
        app_mod.handle_action({"type": "join_as_player", "code": code, "clientId": "h-p1", "name": "Asha"})
        while not stream.empty():
            stream.get_nowait()
        app_mod.handle_action({"type": "join_room", "code": code, "clientId": "h-p2", "name": "Bala"})
        self.assertFalse(stream.empty(), "a player who joined again gets updates")
        with app_mod.state_lock:
            self.assertTrue(app_mod._is_room_member(app_mod.rooms[code], "h-p1"))


class TestInsightsFrontendRendering(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_admin_ui_renders_insights_range_toggle_and_zero_denominators(self):
        admin_js = PUBLIC / "admin.js"
        admin_css = PUBLIC / "admin.css"
        css_text = admin_css.read_text(encoding="utf-8")

        # Verify dark mode and accessible touch/focus CSS rules exist
        self.assertIn('html[data-theme="dark"] .admin-heat-cell.is-lvl-4', css_text)
        self.assertIn(".admin-insights-section .admin-seg-btn:focus-visible", css_text)
        self.assertIn("min-height: 44px;", css_text)

        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");
            const flush = () => new Promise(setImmediate);

            const makeWindow = (retPct, repPct, sseRate, dcPct, peakCount, iosTotal) => ({
              retention: {
                uniqueDevices: retPct === null ? 0 : 10,
                returningDevices: retPct === null ? 0 : 4,
                newDevices: retPct === null ? 0 : 6,
                returningDevicePct: retPct,
                uniqueHosts: repPct === null ? 0 : 5,
                repeatHosts: repPct === null ? 0 : 2,
                repeatHostPct: repPct,
              },
              sse: {
                rooms: sseRate === null ? 0 : 4,
                reconnects: sseRate === null ? 0 : 3,
                reconnectRatePerRoom: sseRate,
              },
              dailyChallenge: {
                started: dcPct === null ? 0 : 10,
                completed: dcPct === null ? 0 : 7,
                toMultiplayer: dcPct === null ? 0 : 3,
                completionRatePct: dcPct,
                toMultiplayerFromStartedPct: dcPct === null ? null : 30.0,
                toMultiplayerFromCompletedPct: dcPct === null ? null : 42.9,
              },
              deviceMix: {
                totalEvents: iosTotal,
                buckets: [
                  { key: "ios", label: "iOS", visits: iosTotal, joins: 0, total: iosTotal, sharePct: iosTotal ? 100.0 : null },
                  { key: "android", label: "Android", visits: 0, joins: 0, total: 0, sharePct: iosTotal ? 0.0 : null },
                  { key: "desktop", label: "Desktop", visits: 0, joins: 0, total: 0, sharePct: iosTotal ? 0.0 : null },
                  { key: "tv", label: "TV / Host Display", visits: 0, joins: 0, total: 0, sharePct: iosTotal ? 0.0 : null },
                ],
              },
              landingPaths: {
                totalVisits: iosTotal,
                rows: iosTotal ? [{ path: "/daily", visits: iosTotal, sharePct: 100.0 }] : [],
              },
              languages: { totalEvents: iosTotal, minCohortUniqueDevices: 5, buckets: iosTotal ? [{ key: "en-IN", label: "en-IN", count: iosTotal, uniqueDevices: 5, sharePct: 100.0 }] : [] },
              timeZoneRegions: { totalEvents: iosTotal, minCohortUniqueDevices: 5, buckets: iosTotal ? [{ key: "North America", label: "North America", count: iosTotal, uniqueDevices: 5, sharePct: 100.0 }] : [] },
              peakPlayHours: {
                timezone: "UTC",
                totalRooms: peakCount,
                maxCount: peakCount,
                peak: peakCount ? { day: "Sat", dayIndex: 5, hour: 20, count: peakCount } : null,
                days: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day, idx) => ({
                  day,
                  dayIndex: idx,
                  hours: Array.from({ length: 24 }, (_, h) => (idx === 5 && h === 20 ? peakCount : 0)),
                  total: idx === 5 ? peakCount : 0,
                })),
              },
            });

            const overviewPayload = {
              generatedAt: Date.now(),
              health: { activeRooms: 0, activeSse: 0 },
              summary: { today: {}, last7d: {}, last30d: {} },
              limits: {},
              liveRooms: [],
              games: [],
              timeline: [],
              growth: { today: {}, last7d: {}, last30d: {}, rates7d: {}, rates30d: {} },
              insights: {
                minCohortUniqueDevices: 5,
                last7d: makeWindow(null, null, null, null, 0, 0),
                last30d: makeWindow(40.0, 40.0, 0.75, 70.0, 6, 12),
              },
              feedback: { recent: [] },
              deployment: {},
            };

            const container = {};
            const rangeButtons = [];
            const context = vm.createContext({
              window: { location: { pathname: "/admin", hash: "", search: "" } },
              document: {
                getElementById: (id) => (id === "admin-analytics-root" ? container : null),
                querySelectorAll: (sel) => {
                  if (sel === "[data-insights-range]") {
                    rangeButtons.length = 0;
                    for (const val of ["7", "30"]) {
                      const btn = { dataset: { insightsRange: val }, addEventListener: (_, fn) => { btn.click = fn; } };
                      rangeButtons.push(btn);
                    }
                    return rangeButtons;
                  }
                  return [];
                },
              },
              URLSearchParams,
              setInterval: () => 1,
              clearInterval: () => {},
              fetch: async (url) => ({
                ok: true,
                status: 200,
                json: async () => (url === "/api/analytics/config" ? { authenticated: true } : overviewPayload),
              }),
            });
            vm.runInContext(source, context);
            const admin = context.window.ChaiAdmin;
            admin.setActiveTab("analytics", { silent: true });
            admin.mountFullView();
            (async () => {
              await flush();
              await flush();
              const html30 = container.innerHTML;
              // Placement: directly below Game Performance and above Recent Player Feedback
              const idxGame = html30.indexOf("Game Performance");
              const idxInsights = html30.indexOf("Audience, Retention &amp; Connection Insights");
              const idxFeedback = html30.indexOf("Recent Player Feedback");
              assert.ok(idxGame > 0 && idxInsights > idxGame && idxFeedback > idxInsights, "Section placement mismatch");
              // Default 30d active
              assert.ok(html30.includes('data-insights-range="30" aria-pressed="true"'));
              assert.ok(html30.includes('data-insights-range="7" aria-pressed="false"'));
              assert.ok(html30.includes("40.0%"));
              assert.ok(html30.includes("0.75"));
              assert.ok(html30.includes("70.0%"));
              assert.ok(html30.includes("TV / Host Display"));
              assert.ok(html30.includes("Daily device totals; buckets below 5 devices on a day are rolled into Other before combining."));
              assert.ok(html30.includes("30.0% of started"));
              assert.ok(html30.includes("Peak window: Sat 20:00 UTC (6 rooms)"));
              assert.ok(!html30.includes("NaN") && !html30.includes("Infinity"));

              // Toggle to 7d (all zero denominators -> must render em-dash, never NaN/Infinity)
              rangeButtons[0].click();
              const html7 = container.innerHTML;
              const insights7 = html7.slice(html7.indexOf("admin-insights-section"));
              assert.ok(insights7.includes('data-insights-range="7" aria-pressed="true"'));
              assert.ok(insights7.includes('data-insights-range="30" aria-pressed="false"'));
              assert.ok(insights7.includes(">—<"));
              assert.ok(!insights7.includes("NaN") && !insights7.includes("Infinity"));
              assert.ok(!insights7.includes("— / room"));
            })().catch((e) => { console.error(e); process.exit(1); });
        """
        out = subprocess.run(["node", "-e", harness, str(admin_js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_connection_js_drops_handoff_flag_after_handoff_connects(self):
        conn_js = PUBLIC / "connection.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");

            const openedUrls = [];
            const timers = [];
            class FakeEventSource {
              constructor(url) {
                this.url = url;
                this.readyState = 0; // CONNECTING
                this.closed = false;
                openedUrls.push(url);
                FakeEventSource.latest = this;
              }
              close() {
                this.closed = true;
                this.readyState = 2; // CLOSED
              }
            }
            FakeEventSource.CONNECTING = 0;
            FakeEventSource.OPEN = 1;
            FakeEventSource.CLOSED = 2;

            const state = { roomCode: "ABCD", clientId: "player-1", eventSource: null, room: { code: "ABCD" } };
            const context = vm.createContext({
              state,
              EventSource: FakeEventSource,
              AbortController: class { constructor() { this.signal = {}; } abort() {} },
              document: { getElementById: () => null, visibilityState: "visible" },
              setTimeout: (fn) => { timers.push(fn); return timers.length; },
              clearTimeout: () => {},
              apiFetch: async () => ({ ok: true, data: { room: { code: "ABCD", players: [] } } }),
              render: () => {},
              showToast: () => {},
              clearRoomSession: () => {},
              closeLeaveModal: () => {},
              recordClientError: () => {},
              window: { soundFX: { join() {}, lock() {}, roundStart() {}, reveal() {}, pairMatch() {}, scored() {}, win() {} } },
            });
            vm.runInContext(source, context);

            // 1. Initial connect -> no handoff=1
            context.connectSSE();
            assert.equal(openedUrls.length, 1);
            assert.ok(!openedUrls[0].includes("handoff=1"));

            // 2. Server sends deploy handoff reconnect message -> opens stream with handoff=1
            FakeEventSource.latest.onmessage({ data: JSON.stringify({ type: "reconnect" }) });
            const handoffTimer = timers.pop();
            handoffTimer();
            assert.equal(openedUrls.length, 2);
            assert.ok(openedUrls[1].includes("handoff=1"));

            // 3. Handoff stream opens successfully
            const handoffEs = FakeEventSource.latest;
            handoffEs.readyState = FakeEventSource.OPEN;
            handoffEs.onopen();

            // 4. Later real network drop (readyState drops to CONNECTING, NOT CLOSED)
            handoffEs.readyState = FakeEventSource.CONNECTING;
            handoffEs.onerror();
            assert.equal(handoffEs.closed, true, "handoff EventSource must be closed so browser cannot auto-retry with handoff=1");
            assert.equal(state.eventSource, null);

            // 5. Resync timer runs and opens a fresh EventSource WITHOUT handoff=1 (with reconnect=1)
            const resyncFn = timers.pop();
            Promise.resolve(resyncFn()).then(() => {
              assert.equal(openedUrls.length, 3);
              assert.ok(!openedUrls[2].includes("handoff=1"), "post-handoff reconnect must NOT keep handoff=1");
              assert.ok(openedUrls[2].includes("reconnect=1"), "post-handoff reconnect must send reconnect=1");
            }).catch((e) => { console.error(e); process.exit(1); });
        """
        out = subprocess.run(["node", "-e", harness, str(conn_js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_connection_js_distinguishes_kicked_vs_ended_room_toast(self):
        conn_js = PUBLIC / "connection.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");

            const toasts = [];
            let nextResponse = { ok: true, data: { type: "session_expired", reason: "not_in_room" } };
            const state = { roomCode: "ABCD", clientId: "player-2", eventSource: null, room: { code: "ABCD" } };
            const context = vm.createContext({
              state,
              EventSource: class { close() {} },
              AbortController: class { constructor() { this.signal = {}; } abort() {} },
              document: { getElementById: () => null, visibilityState: "visible" },
              setTimeout: () => 1,
              clearTimeout: () => {},
              apiFetch: async () => nextResponse,
              render: () => {},
              showToast: (msg) => toasts.push(msg),
              clearRoomSession: () => {},
              closeLeaveModal: () => {},
              recordClientError: () => {},
              window: { soundFX: { join() {}, lock() {}, roundStart() {}, reveal() {}, pairMatch() {}, scored() {}, win() {} } },
            });
            vm.runInContext(source, context);

            (async () => {
              await context.resyncRoom();
              assert.equal(toasts[0], "You are no longer in that room.");
              assert.ok(!toasts[0].includes("That room ended"));

              state.roomCode = "WXYZ";
              state.room = { code: "WXYZ" };
              nextResponse = { ok: true, data: { type: "session_expired" } };
              await context.resyncRoom();
              assert.equal(toasts[1], "That room ended. Pick a game to start a new one!");
            })().catch((e) => { console.error(e); process.exit(1); });
        """
        out = subprocess.run(["node", "-e", harness, str(conn_js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_winner_start_own_game_and_growth_landing_paths_send_context(self):
        growth_js = PUBLIC / "growth.js"
        winner_js = PUBLIC / "winner.js"
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const growthSrc = fs.readFileSync(process.argv[1], "utf8");
            const winnerSrc = fs.readFileSync(process.argv[2], "utf8");

            const storage = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k) }; };
            const posted = [];
            const context = vm.createContext({
              URL, URLSearchParams,
              sessionStorage: storage(),
              localStorage: storage(),
              navigator: { language: "te-IN" },
              document: { referrer: "" },
              location: { pathname: "/holiday-party-games", search: "?utm_source=wa", hostname: "chillinwithchai.fun" },
              state: { clientId: "player-99", roomCode: "OLD1", role: "player" },
              apiFetch: async (_url, opts) => { posted.push(JSON.parse(opts.body)); return { ok: true, data: { code: "NEW1" } }; },
              sendAction: async () => ({ ok: true }),
              disconnectRoom: () => {},
              saveSession: () => {},
              connectSSE: () => {},
              showToast: () => {},
            });
            vm.runInContext("window = globalThis", context);
            vm.runInContext(growthSrc, context);
            vm.runInContext(winnerSrc, context);

            // Check landing path classification for real routes
            for (const [raw, expected] of [
              ["/", "/"],
              ["/holiday-party-games", "/holiday-party-games"],
              ["/family-game-night/", "/family-game-night"],
              ["/sankranti-games", "/sankranti-games"],
              ["/games/shooting-stars", "/game/shooting-stars"],
              ["/join/WXYZ", "/play"],
              ["/room/ABCD", "/play"],
              ["/feedback", "/feedback"],
              ["/privacy", "/privacy"],
            ]) {
              context.location.pathname = raw;
              assert.equal(context.getClientContext().landingPath, expected, raw);
            }

            // startOwnGame ("start your own room") must include client context (language, timeZone, viewMode, landingPath)
            context.location.pathname = "/room/OLD1";
            context.startOwnGame({ code: "OLD1", gameId: "great-minds" }).then((ok) => {
              assert.equal(ok, true);
              assert.equal(posted.length, 1);
              assert.equal(posted[0].type, "create_room");
              assert.equal(posted[0].language, "te-IN");
              assert.equal(posted[0].landingPath, "/play");
              assert.equal(posted[0].viewMode, "");
              assert.equal(typeof posted[0].timeZone, "string");
            }).catch((e) => { console.error(e); process.exit(1); });
        """
        out = subprocess.run(["node", "-e", harness, str(growth_js), str(winner_js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == "__main__":
    unittest.main()
