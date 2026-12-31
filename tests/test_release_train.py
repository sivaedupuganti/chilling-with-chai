import unittest

from scripts import release_train as train

LIVE, HEAD = "a" * 40, "c" * 40
ORDER = ["a" * 7, "b" * 7, "c" * 7]


def older(a, b):
    return ORDER.index(a[:7]) <= ORDER.index(b[:7])


def publish(sha, status="completed", conclusion="success", minute=0):
    return {"display_title": f"Publish #1 something · {sha[:7]}", "status": status, "conclusion": conclusion,
            "created_at": f"2026-12-31T09:{minute:02}:00Z"}


def cut(publish_runs=(), stage_runs=(), changed=("public/app.js",), live=LIVE):
    return train.decide(HEAD, live, list(publish_runs), list(stage_runs), list(changed), older)[0]


class TestReleaseTrain(unittest.TestCase):
    def test_cuts_when_nothing_waits(self):
        self.assertTrue(cut([publish(LIVE)]))

    def test_the_version_is_found_after_a_title_somebody_typed(self):
        # publish.yml adds the full version to every title.
        back = publish(LIVE, minute=9)
        back["display_title"] = f"Going back, scores broken · {LIVE}"
        self.assertFalse(cut([publish(LIVE), publish("b" * 7, minute=5), back]))

    def test_a_waiting_or_running_release_locks_staging(self):
        self.assertFalse(cut([publish("b" * 7, "waiting", None)]))
        self.assertFalse(cut([publish("b" * 7, "in_progress", None)]))

    def test_nothing_is_cut_after_a_rejection_until_admin_asks(self):
        self.assertFalse(cut([publish(LIVE), publish("b" * 7, conclusion="failure", minute=5)]))

    def test_a_replaced_request_does_not_count(self):
        self.assertTrue(cut([publish(LIVE), publish("b" * 7, conclusion="cancelled", minute=5)]))

    def test_going_back_to_an_older_version_pauses(self):
        self.assertFalse(cut([publish("b" * 7), publish(LIVE, minute=5)]))
        self.assertTrue(cut([publish(LIVE), publish("b" * 7, minute=5)], live="b" * 40))

    def test_documents_alone_are_not_cut(self):
        self.assertFalse(cut(changed=["docs/RELEASE_PROCESS.md", ".agents/agents/staging-tester.md", "tests/test_x.py"]))
        self.assertTrue(cut(changed=[], live=""))  # the live site did not answer

    def test_waits_for_a_running_test_and_for_main_to_move_after_a_failure(self):
        self.assertFalse(cut(stage_runs=[{"status": "in_progress", "head_sha": "b" * 40}]))
        failed = {"status": "completed", "conclusion": "failure", "created_at": "1"}
        self.assertFalse(cut(stage_runs=[{**failed, "head_sha": HEAD}]))
        self.assertTrue(cut(stage_runs=[{**failed, "head_sha": "b" * 40}]))

    def test_an_update_is_refused_only_while_publishing(self):
        self.assertTrue(train.publishing([publish(LIVE, "in_progress", None)]))
        self.assertFalse(train.publishing([publish(LIVE, "waiting", None), publish(LIVE)]))

    def test_a_version_is_not_offered_twice(self):
        self.assertTrue(train.offered([publish(HEAD, "waiting", None)], HEAD))
        self.assertTrue(train.offered([publish(HEAD)], HEAD))
        self.assertFalse(train.offered([publish(LIVE)], HEAD))
        for ended in ("failure", "cancelled"):  # rejected, failed or replaced: Update release may offer it again
            self.assertFalse(train.offered([publish(LIVE), publish(HEAD, conclusion=ended, minute=5)], HEAD), ended)
        self.assertFalse(train.offered([publish(HEAD), publish(LIVE, minute=5)], HEAD))  # went back since

    def test_a_version_answered_during_its_tests_is_not_offered_again(self):
        rejected = [publish(LIVE), publish(HEAD, conclusion="failure", minute=5)]
        self.assertTrue(train.offered(rejected, HEAD, "2026-12-31T09:03:00Z"))
        self.assertFalse(train.offered(rejected, HEAD, "2026-12-31T09:07:00Z"))  # Update release, after the rejection

    def test_a_release_takes_a_set_of_prs_unless_one_has_waited_too_long(self):
        now, hour = 100_000, 60 * 60
        self.assertEqual(train.batch_wait([now], now), 4 * hour)
        self.assertEqual(train.batch_wait([now, now - 3 * hour], now), hour)
        self.assertEqual(train.batch_wait([now - 4 * hour], now), 0)
        self.assertEqual(train.batch_wait([now, now, now], now), 0)
        self.assertEqual(train.batch_wait([], now), 0)

    def test_an_update_withdraws_the_older_request_but_not_one_to_go_back(self):
        def withdrawn(live, *shas):
            runs = [publish(sha, "waiting", None) for sha in shas] + [publish(live)]
            return [train.version_of(r)[0] for r in train.replaced(runs, live, HEAD, older)]

        self.assertEqual(withdrawn(LIVE, "b" * 7), ["b"])
        self.assertEqual(withdrawn("b" * 40, "a" * 7), [])
        self.assertEqual(withdrawn(LIVE, HEAD), [])
        self.assertEqual(train.replaced([publish("b" * 7, "waiting", None)], "", HEAD, older), [])

    def test_a_failed_update_puts_the_waiting_version_back(self):
        def back(live, publishes=(), tests=()):
            return train.put_back([*publishes, publish(live)], tests, live, older)[:1]

        waiting = publish("b" * 7, "waiting", None, 5)
        self.assertEqual(back(LIVE, [waiting]), "b")
        self.assertEqual(back(LIVE, tests=[{"head_sha": "b" * 40, "status": "in_progress"}]), "b")  # its results are due
        self.assertEqual(back(LIVE), "")
        self.assertEqual(back("b" * 40, [publish("a" * 7, "waiting", None, 5)]), "")  # going back is not tried on Staging
        self.assertEqual(train.put_back([waiting], [], "", older), "")


if __name__ == "__main__":
    unittest.main()
