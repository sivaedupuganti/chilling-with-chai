"""The room menu is a keyboard-accessible disclosure outside the live room view."""

import re
import unittest

from tests.frontend import INDEX_HTML


class TestRoomMenu(unittest.TestCase):
    def test_disclosure_and_reconnect_status_live_in_the_static_header(self):
        header = INDEX_HTML.split('<header id="topbar"', 1)[1].split("</header>", 1)[0]
        trigger = re.search(r'<button\b[^>]*\bid="btn-room-menu"[^>]*>', header)
        self.assertIsNotNone(trigger)
        self.assertIn('aria-label="Room menu"', trigger[0])
        self.assertIn('aria-expanded="false"', trigger[0])
        self.assertIn('aria-controls="room-menu-actions"', trigger[0])
        actions = header.split('<div id="room-menu-actions"', 1)[1].split('<div id="connection-status"', 1)[0]
        self.assertCountEqual(
            re.findall(r'<button\b[^>]*\bid="([^"]+)"', actions),
            ["btn-edit-name", "btn-rules", "btn-mute", "btn-theme", "btn-ingame-feedback", "btn-leave"],
        )
        self.assertRegex(header, r'id="connection-status"[^>]+role="status"')


if __name__ == "__main__":
    unittest.main()
