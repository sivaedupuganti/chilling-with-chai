"""Issue #95: phones got stuck on an old screen when their live stream went silent without an error."""

import http.client
import json
import queue
import re
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch

import server.app as app_mod
from tests.frontend import JS as APP_JS


def js_ms(name: str) -> int:
    return int(re.search(rf"const {name} = (\d+);", APP_JS)[1])


class TestServerStream(unittest.TestCase):
    def test_full_queue_keeps_the_newest_message(self):
        q = queue.Queue(maxsize=3)
        for n in range(10):
            app_mod.push_message(q, {"n": n})
        self.assertEqual([q.get_nowait()["n"] for _ in range(3)], [7, 8, 9])

    def test_slow_browser_still_gets_the_finished_screen(self):
        _, created = app_mod.handle_action({"type": "create_room", "clientId": "h95", "gameId": "starshot"})
        code = created["code"]
        q = queue.Queue(maxsize=2)
        try:
            app_mod.subscribers[code] = [("h95", q)]
            room = app_mod.rooms[code]
            for phase in ("writing", "reveal", "scored", "finished"):
                room["phase"] = phase
                app_mod.broadcast_room(room)
            phases = [q.get_nowait()["room"]["phase"] for _ in range(q.qsize())]
            self.assertEqual(phases[-1], "finished")
        finally:
            app_mod.rooms.pop(code, None)
            app_mod.subscribers.pop(code, None)

    def test_quiet_stream_sends_a_ping_the_page_can_see(self):
        _, created = app_mod.handle_action({"type": "create_room", "clientId": "h95b", "gameId": "starshot"})
        code = created["code"]
        server = app_mod.ArcadeHTTPServer(("127.0.0.1", 0), app_mod.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        try:
            with patch.object(app_mod, "SSE_PING_SECONDS", 0.05):
                conn.request("GET", f"/api/events?room={code}&clientId=h95b")
                resp = conn.getresponse()
                types = []
                while "ping" not in types and len(types) < 10:
                    line = resp.readline().decode()
                    if line.startswith("data: "):
                        types.append(json.loads(line[6:])["type"])
            self.assertEqual(types[0], "state")
            self.assertEqual(types[-1], "ping")
        finally:
            conn.close()
            server.shutdown()
            server.server_close()
            app_mod.rooms.pop(code, None)

    def test_a_phone_misses_two_pings_before_it_reconnects(self):
        self.assertGreater(js_ms("STREAM_SILENT_MS"), 2 * app_mod.SSE_PING_SECONDS * 1000)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestBrowserWatchdog(unittest.TestCase):
    def test_only_a_silent_stream_on_a_visible_page_is_replaced(self):
        start = APP_JS.index("function checkStream() {")
        check = APP_JS[start : APP_JS.index("function onVisibilityChange() {", start)]
        script = f"""
          const STREAM_SILENT_MS = {js_ms("STREAM_SILENT_MS")};
          let now = 1000000, resyncs = 0, streamHeardAt = now;
          Date.now = () => now;
          const document = {{ visibilityState: "visible" }};
          const state = {{ room: {{}}, eventSource: {{}} }};
          const resyncRoom = () => {{ resyncs += 1; }};
          {check}
          const out = [];
          const step = (ms) => {{ now += ms; checkStream(); out.push(resyncs); }};
          step(STREAM_SILENT_MS - 1);            // still fine
          step(1);                               // silent for too long
          step(2000);                            // that attempt gets time
          streamHeardAt = now; step(5000);       // pings are back
          document.visibilityState = "hidden"; step(STREAM_SILENT_MS * 2);
          document.visibilityState = "visible"; state.room = null; step(0);  // left the room
          console.log(JSON.stringify(out));
        """
        done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [0, 1, 1, 1, 1, 1])

    def test_watchdog_runs_and_every_message_counts(self):
        self.assertIn("setInterval(checkStream,", APP_JS)
        handler = APP_JS[APP_JS.index("es.onmessage = ") : APP_JS.index("JSON.parse(evt.data)")]
        self.assertIn("streamHeardAt = Date.now()", handler)


if __name__ == "__main__":
    unittest.main()
