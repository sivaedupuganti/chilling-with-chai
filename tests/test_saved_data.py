import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import check_saved_data

ROOT = Path(__file__).resolve().parents[1]


class TestSavedData(unittest.TestCase):
    """The check that tests.yml runs against the live version, here with this version on both sides."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.data = Path(tmp.name)
        cls.count = check_saved_data.save(cls.data, ["flag-quest"])

    def read(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_saved_data.py"), "--read", str(self.data)],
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

    def test_lost_site_data_is_noticed(self):
        # The server starts from nothing when it does not find the lists it knows.
        self.changed(self.data / "arcade.json", lambda data: data.update(accounts=data.pop("users")))
        code, out = self.read()
        self.assertEqual(code, 1)
        self.assertIn("accounts is lost or changed", out)


if __name__ == "__main__":
    unittest.main()
