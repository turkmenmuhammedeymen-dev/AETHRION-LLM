from __future__ import annotations

import unittest
from types import SimpleNamespace

from ci.verify_hf_deploy import upload_folder_with_retry


class FakeHubError(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.response = SimpleNamespace(status_code=status_code)


class FakeAPI:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = 0

    def upload_folder(self, **kwargs):
        self.calls += 1
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class UploadRetryTests(unittest.TestCase):
    def test_retries_transient_503_and_returns_commit(self):
        commit = SimpleNamespace(oid="abc123")
        api = FakeAPI([FakeHubError(503), FakeHubError(503), commit])
        delays = []
        result = upload_folder_with_retry(api, sleep=delays.append, repo_id="space")
        self.assertIs(result, commit)
        self.assertEqual(api.calls, 3)
        self.assertEqual(delays, [5, 10])

    def test_does_not_retry_permission_errors(self):
        api = FakeAPI([FakeHubError(403), SimpleNamespace(oid="never")])
        delays = []
        with self.assertRaisesRegex(FakeHubError, "HTTP 403"):
            upload_folder_with_retry(api, sleep=delays.append, repo_id="space")
        self.assertEqual(api.calls, 1)
        self.assertEqual(delays, [])

    def test_stops_after_max_attempts(self):
        api = FakeAPI([FakeHubError(503), FakeHubError(503), FakeHubError(503)])
        delays = []
        with self.assertRaisesRegex(FakeHubError, "HTTP 503"):
            upload_folder_with_retry(api, sleep=delays.append, max_attempts=3, repo_id="space")
        self.assertEqual(api.calls, 3)
        self.assertEqual(delays, [5, 10])


if __name__ == "__main__":
    unittest.main()
