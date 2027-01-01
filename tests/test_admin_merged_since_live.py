import unittest
from unittest.mock import patch

from server.github_feedback import GitHubFeedbackService


def closed_pr(number):
    stamp = f"2026-01-01T{number // 60:02d}:{number % 60:02d}:00Z"
    return {
        "number": number,
        "title": f"PR {number}",
        "merged_at": stamp,
        "updated_at": stamp,
        "merge_commit_sha": f"{number:040x}",
    }


class MergedSinceLiveTests(unittest.TestCase):
    def fetch(self, count, failing_page=0, **kwargs):
        prs = [closed_pr(n) for n in range(count, 0, -1)]
        requests = []

        def github(method, path, **_):
            requests.append(path)
            per_page = int(path.split("per_page=")[1].split("&")[0])
            page = int(path.split("&page=")[1]) if "&page=" in path else 1
            if page == failing_page:
                return 502, {}
            return 200, prs[(page - 1) * per_page : page * per_page]

        service = GitHubFeedbackService()
        with patch.object(service, "_github_request", side_effect=github):
            found = service.list_merged_pull_requests(limit=20, **kwargs)["pullRequests"]
        return [pr["number"] for pr in found], requests

    def test_list_reaches_back_to_the_live_version(self):
        numbers, requests = self.fetch(200, since_sha=f"{140:040x}")
        self.assertEqual(numbers, list(range(200, 139, -1)))
        self.assertEqual(len(requests), 2)

    def test_list_keeps_its_length_when_the_live_version_is_recent(self):
        numbers, requests = self.fetch(200, since_sha=f"{198:040x}")
        self.assertEqual(len(numbers), 20)
        self.assertEqual(len(requests), 1)

    def test_unknown_live_version_does_not_grow_the_list(self):
        numbers, requests = self.fetch(400, since_sha="f" * 40)
        self.assertEqual(len(numbers), 20)
        self.assertEqual(len(requests), 5)

    def test_a_failing_later_page_keeps_the_pages_already_fetched(self):
        numbers, requests = self.fetch(200, failing_page=2, since_sha=f"{140:040x}")
        self.assertEqual(numbers, list(range(200, 180, -1)))
        self.assertEqual(len(requests), 2)


if __name__ == "__main__":
    unittest.main()
