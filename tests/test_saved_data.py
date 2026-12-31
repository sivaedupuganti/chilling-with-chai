import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import check_saved_data

ROOT = Path(__file__).resolve().parents[1]


# Where each of these games keeps its round. Without it, the server shows an empty one instead of failing.
STATE = {
    "english-codenames": "codenames", "mind-dial": "mindDial", "hidden-artist": "hiddenArtist", "most-likely-to": "mostLikely",
}


class TestSavedData(unittest.TestCase):
    """The check that tests.yml runs against the live version, here with this version on both sides."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.data, cls.own = Path(tmp.name) / "data", Path(tmp.name) / "own"
        cls.count = check_saved_data.save(cls.data, ["flag-quest", *STATE])
        shutil.copytree(cls.data, cls.own)

    def read(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_saved_data.py"), "--read", str(self.data), "--own", str(self.own)],
            cwd=ROOT, env={**os.environ, "ARCADE_DATA_DIR": str(self.data)}, capture_output=True, text=True,
        )
        return result.returncode, result.stdout + result.stderr

    def changed(self, path, change):
        """Save it the way a version with another format would, until the test ends."""
        before = path.read_text(encoding="utf-8")
        self.addCleanup(path.write_text, before, encoding="utf-8")
        data = json.loads(before)
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_the_same_version_reads_its_own_data(self):
        self.assertGreater(self.count, 3)
        self.assertEqual(self.read()[0], 0, self.read()[1])

    def test_a_room_in_another_format_is_noticed(self):
        path = next(p for p in sorted((self.data / "rooms").glob("*.json")) if json.loads(p.read_text())["phase"] == "writing")
        self.changed(path, lambda room: room.update(settings=list(room["settings"].items())))
        code, out = self.read()
        self.assertEqual(code, 1)
        self.assertIn("A room of flag-quest in writing", out)

    def test_a_lost_round_is_noticed(self):
        def rename(room):
            field = STATE.get(room["gameId"])
            if field in room:
                room["renamed"] = room.pop(field)

        for path in (self.data / "rooms").glob("*.json"):
            self.changed(path, rename)
        code, out = self.read()
        self.assertEqual(code, 1)
        for game, field in STATE.items():
            self.assertIn(f"Rooms of {game}: {field} is gone", out)

    def test_a_field_lost_inside_a_round_is_noticed(self):
        def rename(room):
            for card in (room.get("codenames") or {}).get("board") or []:
                card["text"] = card.pop("word")

        for path in (self.data / "rooms").glob("*.json"):
            self.changed(path, rename)
        self.assertEqual(self.read()[0], 1)

    def test_a_new_field_is_fine(self):
        def add(room):
            room["added"] = {"x": 1}
            for player in room["players"]:
                player["added"] = 1

        for path in (self.data / "rooms").glob("*.json"):
            self.changed(path, add)
        self.assertEqual(self.read()[0], 0, self.read()[1])

    def test_lost_site_data_is_noticed(self):
        # The server starts from nothing when it does not find the lists it knows.
        self.changed(self.data / "arcade.json", lambda data: data.update(accounts=data.pop("users")))
        code, out = self.read()
        self.assertEqual(code, 1)
        self.assertIn("accounts is lost or changed", out)


if __name__ == "__main__":
    unittest.main()
