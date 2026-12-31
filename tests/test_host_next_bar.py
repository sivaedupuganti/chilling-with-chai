import re
import unittest
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"


class HostNextBarTests(unittest.TestCase):
    def test_result_screens_mark_the_hosts_button_only(self):
        for name, count in (
            ("room.js", 3),
            ("most-likely.js", 1),
            ("mind-dial.js", 1),
            ("starshot-view.js", 1),
            ("imposter.js", 1),
        ):
            source = (PUBLIC / name).read_text(encoding="utf-8")
            self.assertEqual(source.count('${room.isHost ? " host-next" : ""}'), count, name)

    def test_phone_styles_pin_the_button_and_leave_room_under_the_page(self):
        css = (PUBLIC / "phone.css").read_text(encoding="utf-8")
        self.assertIn(".view-root:has(.host-next)", css)
        rule = css.split("\n  .host-next {", 1)[1].split("}", 1)[0]
        self.assertIn("position: fixed", rule)

    def test_imposter_result_actions_centers_bottom_bar_buttons(self):
        js = (PUBLIC / "imposter.js").read_text(encoding="utf-8")
        self.assertIn('class="host-controls imp-result-actions${room.isHost ? " host-next" : ""}"', js)

        css = (PUBLIC / "imposter.css").read_text(encoding="utf-8")
        result_rules = re.findall(r"(?m)^\.imp-result-actions\s*\{([^}]*)\}", css)
        self.assertTrue(any("justify-content: center" in r for r in result_rules))

        lobby_rule = css.split("\n.imp-lobby-actions,\n.imp-result-actions {", 1)[1].split("}", 1)[0]
        self.assertNotIn("justify-content: center", lobby_rule)


if __name__ == "__main__":
    unittest.main()
