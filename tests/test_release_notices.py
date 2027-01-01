"""One message to Admin when releases stop or are held up. GitHub is a fake."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import release_changes, release_notices, release_support as support
from scripts import release_train as train
from tests.test_release_train import HEAD, LIVE, older, publish

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def rejected():
    return {**publish("b" * 7, conclusion="failure", minute=5), "id": 7, "html_url": "https://run/7"}


def stage(status="completed", conclusion="success", number=3):
    return {"id": number, "head_sha": HEAD, "status": status, "conclusion": conclusion, "created_at": str(number), "html_url": "https://run/3"}


def keys(publishes=(), stages=(), waited=0):
    since = (NOW - timedelta(minutes=waited)).isoformat().replace("+00:00", "Z")
    return [k for k, _ in release_notices.notices(list(publishes), list(stages), lambda run: since if waited else "", NOW, older)]


class TestNotices(unittest.TestCase):
    def test_says_when_releases_are_paused(self):
        self.assertEqual(keys([publish(LIVE), rejected()]), ["paused:7"])
        self.assertEqual(keys([publish(LIVE), publish("b" * 7, "waiting", None, 5)]), [])
        self.assertEqual(keys([publish(LIVE)], [stage()]), [])

    def test_says_when_a_version_failed_on_staging_but_not_when_an_update_was_refused(self):
        self.assertEqual(keys(stages=[stage(conclusion="failure")]), ["failed:3"])
        refused = stage(conclusion="cancelled", number=4)
        self.assertEqual(keys(stages=[refused, stage()]), [])
        self.assertEqual(keys(stages=[stage(number=4), stage(conclusion="failure")]), [])

    def test_says_when_results_are_late(self):
        testing = stage("in_progress", None)
        self.assertEqual(keys(stages=[testing], waited=89), [])
        self.assertEqual(keys(stages=[testing], waited=90), ["late:3"])
        self.assertEqual(keys(stages=[testing]), [])  # the games are still being played

    def tell(self, comments, last=None):
        posted = []
        answers = {"publish": [{**publish(LIVE), "id": 1}, last or rejected()], "stage": []}
        with patch.object(train, "runs", lambda repo, workflow: answers[workflow]), \
                patch.object(train, "is_ancestor", older), \
                patch.object(support, "add_comment", lambda repo, page, body: posted.append(body)):
            release_notices.tell_admin("owner/repo", 5, comments, NOW)
        return posted

    def test_each_event_is_told_once_and_mentions_admin(self):
        posted = self.tell([])
        self.assertEqual(len(posted), 1)
        self.assertIn("\n@owner **Releases are paused.**", posted[0])
        self.assertIn("Update release", posted[0])
        self.assertEqual(self.tell([{"body": posted[0], "user": {"login": "github-actions[bot]"}}]), [])
        # Anyone can comment, so a stranger cannot silence it.
        self.assertEqual(self.tell([{"body": posted[0], "user": {"login": "x"}, "author_association": "NONE"}]), posted)

    def test_the_failed_run_reports_itself_while_its_last_job_still_runs(self):
        running = {**rejected(), "status": "in_progress", "conclusion": None}
        self.assertEqual(self.tell([], running), [])
        with patch.dict("os.environ", {"FAILED_RUN": "7"}):
            self.assertEqual(self.tell([], running), self.tell([]))

    def test_trouble_with_github_does_not_stop_the_page(self):
        with patch.object(train, "runs", side_effect=support.PipelineError("no answer")):
            self.assertIn("no answer", release_notices.tell_admin("owner/repo", 5, [], NOW)[0])

    def test_the_wait_says_once_that_results_are_late(self):
        time, late = [0.0], []
        with patch.object(release_changes, "staging_check", return_value={}), patch("builtins.print"):
            release_changes.wait_for_checks(
                "o/r", [{"issue": 1, "app": True}], HEAD, clock=lambda: time[0],
                sleep=lambda s: time.__setitem__(0, time[0] + s), when_late=lambda: late.append(time[0]),
            )
        self.assertEqual(late, [90 * 60])


if __name__ == "__main__":
    unittest.main()
