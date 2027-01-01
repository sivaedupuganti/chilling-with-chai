"""Sign-in tokens, stored suggestions and the key of the AI service."""

import time
import unittest
from pathlib import Path

from server.auth import create_draft_preview_token, create_session_token, verify_session_token
from server.github_feedback import _public_item
from server.store import ADMIN_EMAIL, store

ROOT = Path(__file__).resolve().parent.parent


class TestReviewFollowUps(unittest.TestCase):
    def test_preview_token_is_not_a_session(self):
        user = store.upsert_user(ADMIN_EMAIL, "Admin", "admin", "")
        self.assertTrue(verify_session_token(create_session_token(user), store))
        self.assertIsNone(verify_session_token(create_draft_preview_token(ADMIN_EMAIL, "great-minds"), store))

    def test_public_suggestion_has_no_contact(self):
        item = {"id": "local-1", "title": "T", "contact": "someone", "context": {}, "notes": [], "body": "b"}
        self.assertEqual(_public_item(item), {"id": "local-1", "title": "T"})

    def test_ai_key_is_not_part_of_an_address(self):
        for name in ("builder.py", "github_feedback.py", "live_validator.py"):
            text = (ROOT / "server" / name).read_text(encoding="utf-8")
            self.assertNotIn("?key=", text, name)
            self.assertIn("x-goog-api-key", text, name)
