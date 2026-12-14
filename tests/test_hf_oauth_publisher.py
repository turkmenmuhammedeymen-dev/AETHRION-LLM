import unittest
from types import SimpleNamespace

from hf_space.hf_oauth_publisher import (
    MAX_UPLOAD_BYTES,
    REQUIRED_OAUTH_SCOPES,
    SPACE_REPOSITORY,
    OAuthPublishError,
    get_oauth_status,
    publish_space_file,
    space_oauth_enabled,
)


class HfOAuthPublisherTests(unittest.TestCase):
    def setUp(self):
        self.profile = SimpleNamespace(username="vizyon2027")
        self.oauth_token = SimpleNamespace(
            token="user-access-token",
            scope="openid profile " + " ".join(sorted(REQUIRED_OAUTH_SCOPES)),
        )
        self.api = FakeHfApi()
        self.api_factory_calls = []

    def test_oauth_controls_are_enabled_only_in_hugging_face_spaces(self):
        self.assertFalse(space_oauth_enabled({}))
        self.assertFalse(space_oauth_enabled({"SPACE_ID": SPACE_REPOSITORY}))
        self.assertFalse(
            space_oauth_enabled({"SYSTEM": "linux", "SPACE_ID": SPACE_REPOSITORY})
        )
        self.assertTrue(
            space_oauth_enabled({"SYSTEM": "spaces", "SPACE_ID": SPACE_REPOSITORY})
        )

    def api_factory(self, token):
        self.api_factory_calls.append(token)
        return self.api

    def test_status_verifies_owner_without_disclosing_token(self):
        status = get_oauth_status(self.profile, self.oauth_token, self.api_factory)

        self.assertIn("@vizyon2027", status)
        self.assertNotIn(self.oauth_token.token, status)
        self.assertEqual(self.api_factory_calls, [self.oauth_token.token])

    def test_status_fails_closed_without_a_session(self):
        status = get_oauth_status(None, None, self.api_factory)

        self.assertIn("unavailable", status)
        self.assertEqual(self.api_factory_calls, [])

    def test_rejects_non_owner_before_api_access(self):
        profile = SimpleNamespace(username="another-user")

        with self.assertRaisesRegex(OAuthPublishError, "Only the @vizyon2027"):
            publish_space_file(
                b"content", "README.md", "Update Space docs", profile, self.oauth_token,
                self.api_factory,
            )

        self.assertEqual(self.api_factory_calls, [])

    def test_requires_pr_discussion_scope_before_api_access(self):
        token = SimpleNamespace(token="user-access-token", scope="read-repos write-repos")

        with self.assertRaisesRegex(OAuthPublishError, "missing required"):
            publish_space_file(
                b"content", "README.md", "Update Space docs", self.profile, token,
                self.api_factory,
            )

        self.assertEqual(self.api_factory_calls, [])

    def test_rejects_api_identity_that_does_not_match_owner(self):
        self.api.account_name = "another-user"

        with self.assertRaisesRegex(OAuthPublishError, "does not verify"):
            publish_space_file(
                b"content", "README.md", "Update Space docs", self.profile, self.oauth_token,
                self.api_factory,
            )

        self.assertEqual(self.api.upload_calls, [])

    def test_rejects_non_allowlisted_path_and_oversized_content(self):
        for content, target in (
            (b"content", "../README.md"),
            (b"x" * (MAX_UPLOAD_BYTES + 1), "README.md"),
        ):
            with self.subTest(target=target), self.assertRaises(OAuthPublishError):
                publish_space_file(
                    content, target, "Update Space docs", self.profile,
                    self.oauth_token, self.api_factory,
                )

        self.assertEqual(self.api_factory_calls, [])

    def test_upload_opens_pr_in_fixed_owner_space_for_each_allowlisted_path(self):
        for target in ("app.py", "README.md", "requirements.txt"):
            with self.subTest(target=target):
                result = publish_space_file(
                    b"reviewed content",
                    target,
                    "Update Space docs",
                    self.profile,
                    self.oauth_token,
                    self.api_factory,
                )

                self.assertIn(
                    "https://huggingface.co/spaces/vizyon2027/AETHRION-LLM/discussions/42",
                    result,
                )
                self.assertEqual(
                    self.api.upload_calls[-1],
                    {
                        "path_or_fileobj": b"reviewed content",
                        "path_in_repo": target,
                        "repo_id": SPACE_REPOSITORY,
                        "repo_type": "space",
                        "commit_message": "Update Space docs",
                        "create_pr": True,
                    },
                )

    def test_rejects_multiline_commit_message(self):
        with self.assertRaisesRegex(OAuthPublishError, "one-line"):
            publish_space_file(
                b"content", "README.md", "first line\nsecond line", self.profile,
                self.oauth_token, self.api_factory,
            )

        self.assertEqual(self.api_factory_calls, [])

    def test_api_errors_are_sanitized(self):
        self.api.fail_upload = True

        with self.assertRaises(OAuthPublishError) as error:
            publish_space_file(
                b"content", "README.md", "Update Space docs", self.profile,
                self.oauth_token, self.api_factory,
            )

        self.assertIn("could not create", str(error.exception))
        self.assertNotIn(self.oauth_token.token, str(error.exception))


class FakeHfApi:
    def __init__(self):
        self.account_name = "vizyon2027"
        self.upload_calls = []
        self.fail_upload = False
        self.upload_error = "request failed with user-access-token"

    def whoami(self):
        return {"name": self.account_name}

    def upload_file(self, **kwargs):
        self.upload_calls.append(kwargs)
        if self.fail_upload:
            raise RuntimeError(self.upload_error)
        return "https://huggingface.co/spaces/vizyon2027/AETHRION-LLM/discussions/42"


if __name__ == "__main__":
    unittest.main()
