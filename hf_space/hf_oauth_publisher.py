import os
import re
from collections.abc import Mapping

SPACE_REPOSITORY = "vizyon2027/AETHRION-LLM"
SPACE_OWNER = SPACE_REPOSITORY.split("/", maxsplit=1)[0]
ALLOWED_SPACE_PATHS = frozenset({"app.py", "README.md", "requirements.txt"})
REQUIRED_OAUTH_SCOPES = frozenset({"read-repos", "write-repos", "write-discussions"})
MAX_UPLOAD_BYTES = 1024 * 1024
MAX_COMMIT_MESSAGE_LENGTH = 120
_PR_URL = re.compile(
    r"https://huggingface\.co/spaces/vizyon2027/AETHRION-LLM/discussions/[0-9]+"
)


class OAuthPublishError(ValueError):
    pass


def space_oauth_enabled(environ=None):
    env = os.environ if environ is None else environ
    return env.get("SYSTEM") == "spaces" and bool(str(env.get("SPACE_ID", "")).strip())


def _create_hf_api(token):
    from huggingface_hub import HfApi

    return HfApi(token=token)


def _profile_username(profile):
    if isinstance(profile, Mapping):
        username = profile.get("username") or profile.get("preferred_username")
    else:
        username = getattr(profile, "username", None)
    return username.strip() if isinstance(username, str) else ""


def _verified_api(profile, oauth_token, api_factory):
    username = _profile_username(profile)
    token = getattr(oauth_token, "token", None)
    scopes = getattr(oauth_token, "scope", "")
    if not username or not isinstance(token, str) or not token:
        raise OAuthPublishError("Sign in with the owner Hugging Face account to publish.")
    if not isinstance(scopes, str) or not REQUIRED_OAUTH_SCOPES.issubset(scopes.split()):
        raise OAuthPublishError("The OAuth session is missing required repository publishing scopes.")
    if username.casefold() != SPACE_OWNER.casefold():
        raise OAuthPublishError(f"Only the @{SPACE_OWNER} account can publish to this Space.")

    try:
        api = api_factory(token)
        account = api.whoami()
    except Exception:  # noqa: BLE001
        raise OAuthPublishError(
            "Hugging Face OAuth verification failed. Please sign in again."
        ) from None
    account_name = account.get("name") if isinstance(account, dict) else None
    if (
        not isinstance(account_name, str)
        or account_name.casefold() != SPACE_OWNER.casefold()
        or account_name.casefold() != username.casefold()
    ):
        raise OAuthPublishError("The OAuth token does not verify as the Space owner.")
    return api


def get_oauth_status(profile, oauth_token, api_factory=_create_hf_api):
    try:
        _verified_api(profile, oauth_token, api_factory)
    except OAuthPublishError as exc:
        return f"Hugging Face publishing unavailable: {exc}"
    return f"Verified @{SPACE_OWNER}. Pull requests can be opened for the owner Space."


def publish_space_file(
    content, target, message, profile, oauth_token, api_factory=_create_hf_api
):
    if not isinstance(target, str) or target not in ALLOWED_SPACE_PATHS:
        raise OAuthPublishError("Choose one of the allowlisted Space files.")
    if not isinstance(content, bytes) or not content:
        raise OAuthPublishError("Upload a non-empty file.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise OAuthPublishError("Uploads are limited to 1 MiB.")
    if (
        not isinstance(message, str)
        or not message.strip()
        or len(message.strip()) > MAX_COMMIT_MESSAGE_LENGTH
        or any(ord(char) < 32 for char in message)
    ):
        raise OAuthPublishError("Enter a one-line commit message of at most 120 characters.")

    api = _verified_api(profile, oauth_token, api_factory)
    try:
        pr_url = api.upload_file(
            path_or_fileobj=content,
            path_in_repo=target,
            repo_id=SPACE_REPOSITORY,
            repo_type="space",
            commit_message=message.strip(),
            create_pr=True,
        )
    except Exception:  # noqa: BLE001
        raise OAuthPublishError(
            "Hugging Face could not create the pull request. Please try again."
        ) from None
    if isinstance(pr_url, str) and _PR_URL.fullmatch(pr_url):
        return f"Pull request created: {pr_url}"
    return "Pull request created. Review it in the owner Space repository."
