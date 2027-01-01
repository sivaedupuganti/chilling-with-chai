"""Sign-in tokens, stored suggestions and the key of the AI service."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.auth import create_draft_preview_token, create_session_token, verify_session_token
from server.github_feedback import GitHubFeedbackService, _public_item
from server.store import ADMIN_EMAIL, ArcadeStore, store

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

    def test_contact_is_in_no_public_answer(self):
        contact, title = "zorblatt-contact", "Add a purple dragon theme to the lobby"
        with tempfile.TemporaryDirectory() as tmp, patch("server.github_feedback.is_github_write_configured", return_value=False):
            service = GitHubFeedbackService(ArcadeStore(Path(tmp) / "store.json"))
            with patch.object(service, "_fetch_open_github_issues", return_value=([], False)):
                status, first = service.submit_feedback("feature", title, "Please", contact=contact, client_id="sender-one")
                self.assertEqual(status, 201)
                local_id = first["issue"]["id"]
                answers = [
                    first["issue"],
                    service.list_open_issues(),
                    service.list_open_issues(compact=True),
                    service.find_similar_issues(title),
                    service.upvote_issue(local_id, client_id="voter-two"),
                    service.upvote_issue(local_id, client_id="voter-two"),
                    service.submit_feedback("feature", title, "Please", client_id="sender-three"),
                ]
        for answer in answers:
            self.assertNotIn(contact, json.dumps(answer))
