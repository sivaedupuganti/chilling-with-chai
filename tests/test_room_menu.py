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
        trigger_body = header[trigger.end() :].split("</button>", 1)[0]
        self.assertNotIn("☰", trigger_body)
        self.assertIn("<svg", trigger_body)
        self.assertIn('stroke="currentColor"', trigger_body)
        self.assertIn('aria-hidden="true"', trigger_body)
        self.assertEqual(len(re.findall(r"<line\b", trigger_body)), 3)
        actions = header.split('<div id="room-menu-actions"', 1)[1].split('<div id="connection-status"', 1)[0]
        self.assertCountEqual(
            re.findall(r'<button\b[^>]*\bid="([^"]+)"', actions),
            ["btn-edit-name", "btn-rules", "btn-mute", "btn-theme", "btn-ingame-feedback", "btn-end-game"],
        )
        self.assertRegex(header, r'id="connection-status"[^>]+role="status"')

    def test_leave_button_is_labeled_and_precedes_the_room_menu(self):
        header = INDEX_HTML.split('<header id="topbar"', 1)[1].split("</header>", 1)[0]
        leave_button = re.search(r'<button\b[^>]*\bid="btn-leave"[^>]*>Leave</button>', header)
        self.assertIsNotNone(leave_button)
        self.assertIn('aria-label="Leave room"', leave_button[0])
        self.assertLess(leave_button.start(), header.index('id="btn-room-menu"'))

    def test_round_pill_has_one_label_for_assistive_technology(self):
        round_pill = INDEX_HTML.split('<span id="round-pill"', 1)[1].split("</div>", 1)[0]
        self.assertIn('<span class="round-label-full">', round_pill)
        self.assertIn('<span class="round-label-compact" aria-hidden="true">', round_pill)


if __name__ == "__main__":
    unittest.main()
