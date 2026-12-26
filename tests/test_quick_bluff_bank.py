"""Unit tests for the expanded Quick Bluff prompt bank and theme packs (Issue #33)."""

import json
import tempfile
import unittest
from pathlib import Path

from server.game_logic import create_room, draw_next_prompt
from server.quick_bluff_bank import (
    QUICK_BLUFF_PACKS,
    QUICK_BLUFF_PROMPTS,
    get_quick_bluff_packs,
    get_quick_bluff_prompts,
)
from server.store import ArcadeStore

BLOCKED_TERMS = {
    "damn",
    "hell",
    "shit",
    "fuck",
    "bitch",
    "asshole",
    "crap",
    "bastard",
    "slur",
    "drunk",
    "vodka",
    "whiskey",
    "cocaine",
    "weed",
}


class TestQuickBluffBank(unittest.TestCase):
    def test_count_and_uniqueness(self):
        self.assertGreaterEqual(len(QUICK_BLUFF_PROMPTS), 80)
        ids = [p["id"] for p in QUICK_BLUFF_PROMPTS]
        texts = [p["text"].strip().lower() for p in QUICK_BLUFF_PROMPTS]
        self.assertEqual(len(ids), len(set(ids)), "Prompt IDs must be unique")
        self.assertEqual(len(texts), len(set(texts)), "Prompt texts must be unique")
        for p in QUICK_BLUFF_PROMPTS:
            self.assertTrue(p["id"])
            self.assertGreaterEqual(len(p["text"].strip()), 15)
            self.assertIn(p["pack"], {"classic", "holiday", "kids", "desi"})

    def test_original_12_prompts_preserved(self):
        by_id = {p["id"]: p["text"] for p in QUICK_BLUFF_PROMPTS}
        for i in range(1, 13):
            self.assertIn(f"qb-{i}", by_id)
        self.assertEqual(by_id["qb-1"], "The worst possible name for a pet goldfish.")
        self.assertEqual(by_id["qb-12"], "A new Olympic sport everyone in this room could medal in.")

    def test_theme_packs_and_filtering(self):
        pack_meta = get_quick_bluff_packs()
        pack_ids = {p["id"] for p in pack_meta}
        self.assertEqual(pack_ids, {"classic", "holiday", "kids", "desi"})
        self.assertEqual(len(QUICK_BLUFF_PACKS), 4)
        for meta in pack_meta:
            self.assertGreaterEqual(meta["count"], 20)
            filtered = get_quick_bluff_prompts(meta["id"])
            self.assertEqual(len(filtered), meta["count"])
            self.assertTrue(all(item["pack"] == meta["id"] for item in filtered))

        self.assertEqual(len(get_quick_bluff_prompts(None)), len(QUICK_BLUFF_PROMPTS))
        self.assertEqual(len(get_quick_bluff_prompts("all")), len(QUICK_BLUFF_PROMPTS))
        self.assertEqual(len(get_quick_bluff_prompts("unknown-pack")), len(QUICK_BLUFF_PROMPTS))

    def test_kid_safe_content(self):
        for p in QUICK_BLUFF_PROMPTS:
            words = {w.strip(".,!?;:'\"()-").lower() for w in p["text"].split()}
            bad = words & BLOCKED_TERMS
            self.assertFalse(bad, f"Inappropriate word(s) {bad} in prompt {p['id']}: {p['text']}")

    def test_zero_repeats_within_full_session(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArcadeStore(Path(tmpdir) / "arcade.json")
            qb = store.get_game("quick-bluff")["live"]
            room = create_room("QBLF", "host-1", game_config=qb)
            seen = set()
            for _ in range(len(QUICK_BLUFF_PROMPTS)):
                prompt = draw_next_prompt(room)
                self.assertNotIn(prompt["id"], seen)
                seen.add(prompt["id"])
            self.assertEqual(len(seen), len(QUICK_BLUFF_PROMPTS))

    def test_store_upgrades_legacy_12_prompt_quick_bluff(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = Path(tmpdir) / "arcade.json"
            base = ArcadeStore(store_path)
            raw = json.loads(store_path.read_text(encoding="utf-8"))
            for g in raw["games"]:
                if g["id"] == "quick-bluff":
                    legacy_prompts = [{"id": f"qb-{i}", "text": f"Legacy prompt {i}"} for i in range(1, 13)]
                    g["live"]["content"]["prompts"] = legacy_prompts
                    g["draft"]["content"]["prompts"] = legacy_prompts
                    g["live"]["content"].pop("packs", None)
                    g["draft"]["content"].pop("packs", None)
            store_path.write_text(json.dumps(raw), encoding="utf-8")

            upgraded = ArcadeStore(store_path)
            qb = upgraded.get_game("quick-bluff")
            self.assertGreaterEqual(len(qb["live"]["content"]["prompts"]), 80)
            self.assertGreaterEqual(len(qb["draft"]["content"]["prompts"]), 80)
            self.assertEqual(len(qb["live"]["content"]["packs"]), 4)
            self.assertEqual(base.get_game("quick-bluff")["live"]["maxPlayers"], 40)


if __name__ == "__main__":
    unittest.main()
