import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"


@unittest.skipUnless(shutil.which("node"), "node is needed to run the page scripts")
class HowtoPicturesTest(unittest.TestCase):
    def test_every_published_game_has_three_pictures(self):
        # Each published game finds its rules entry, and that entry has three steps.
        script = """
const fs = require('fs'); const vm = require('vm');
const box = { document: { addEventListener() {} }, window: {}, MATCH_POINTS_RULE: '' };
vm.createContext(box);
vm.runInContext(fs.readFileSync('public/howto.js', 'utf8'), box);
const dialogs = fs.readFileSync('public/dialogs.js', 'utf8');
const catalog = dialogs.slice(dialogs.indexOf('const GAME_RULES_CATALOG'), dialogs.indexOf('function findGameRules'));
vm.runInContext(catalog + ';globalThis.CATALOG = GAME_RULES_CATALOG;', box);
const out = {};
for (const id of JSON.parse(process.argv[1])) {
  const entry = box.CATALOG.find((g) => g.match(id, ''));
  out[id] = entry ? box.howtoSteps(entry.key, id) : [];
}
process.stdout.write(JSON.stringify(out));
"""
        from scripts.validate_gameplay import PUBLISHED_EXPECTED_GAMES

        result = subprocess.run(
            ["node", "-e", script, json.dumps(PUBLISHED_EXPECTED_GAMES)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        steps = json.loads(result.stdout)
        for game in PUBLISHED_EXPECTED_GAMES:
            with self.subTest(game=game):
                self.assertEqual(len(steps[game]), 3)
                for step in steps[game]:
                    self.assertTrue(step["line"])
                    self.assertIn("<", step["art"])
                    self.assertNotIn("undefined", step["art"])
                    self.assertNotIn("http", step["art"])

    def test_games_with_their_own_player_lobby_show_the_line(self):
        for name in ("room.js", "codenames.js", "imposter.js"):
            with self.subTest(file=name):
                self.assertIn("renderLobbyHowto(room)", (PUBLIC / name).read_text(encoding="utf-8"))

    def test_movement_stops_for_reduced_motion(self):
        css = (PUBLIC / "howto.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion: reduce", css)


if __name__ == "__main__":
    unittest.main()
