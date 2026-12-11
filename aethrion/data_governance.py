"""Human-review attestations required before any AETHRION dataset can train.

This validates documented human attestations; it cannot independently prove authorship,
rights ownership, consent, or reviewer identity. Evidence must be retained and checked
by a responsible human before an approval is entered.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
from typing import Any

SCHEMA = "aethrion-human-review-v1"
AUDIO_MODELS = {"asr", "tts", "vocoder"}

# Open-license pathway, opened by the owner's recorded authorization of 2026-12-11
# (docs/OWNER_DATA_REVIEW_AUTHORIZATION_2026-12-11.md). It permits downloading and training on third-party
# data ONLY when every source carries an allowlisted open license, a pinned revision and content hash.
# Everything else the 2026-11-17 record forbids stays forbidden: paid acquisition, accepting provider
# terms, gated/restricted data, personal data, private chats, voice/speaker data and SAFE data.
OPEN_SCHEMA = "aethrion-open-license-review-v1"
OPEN_LICENSES = frozenset({
    "CC0-1.0", "CC-BY-4.0", "CC-BY-3.0", "CC-BY-SA-4.0", "CC-BY-SA-3.0",
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense", "PSF-2.0",
})
OPEN_LICENSE_MODELS = frozenset({
    "base", "chat", "code", "research", "document", "vision", "image", "3d",
})
OPEN_REQUIRED_CHECKS = (
    "license_allowlist_verified", "revision_pinned", "content_hash_recorded",
    "deduplicated", "privacy_filtered", "split_source_disjoint",
)
OWNER_AUTHORIZATION_URI = (
    "https://github.com/turkmenmuhammedeymen-dev/AETHRION-LLM/blob/main/"
    "docs/OWNER_DATA_REVIEW_AUTHORIZATION_2026-12-11.md"
)


class GovernanceError(ValueError):
    """Missing, malformed, or incomplete dataset governance evidence."""


def review_template(model_id: str) -> dict[str, Any]:
    """Return a deliberately unapproved review record for a human to complete."""
    return {
        "schema": SCHEMA,
        "model_id": model_id,
        "approval_status": "pending",
        "author_role": "",
        "authorship_attested": False,
        "first_party_origin_attested": False,
        "rights_holder_role": "",
        "rights_attested": False,
        "source_rights_reviewed": False,
        "privacy_reviewed": False,
        "quality_reviewed": False,
        "reviewer_role": "",
        "reviewed_at": "",
        "evidence_uri": "",
        "speaker_consent_reviewed": False,
        "safety_reviewed": False,
    }


def open_license_template(model_id: str) -> dict[str, Any]:
    """Return a deliberately unapproved open-license record to be completed from measured facts."""
    return {
        "schema": OPEN_SCHEMA,
        "model_id": model_id,
        "approval_status": "pending",
        "owner_authorization_uri": OWNER_AUTHORIZATION_URI,
        "human_review_performed": False,
        "sources": [],
        "automated_checks": {name: False for name in OPEN_REQUIRED_CHECKS},
        "attribution_file": "",
        "generated_at": "",
    }


def is_open_license_record(record: Any) -> bool:
    return isinstance(record, dict) and record.get("schema") == OPEN_SCHEMA


def validate_open_license_record(record: Any, *, model_id: str) -> dict[str, Any]:
    """Fail closed unless every source is allowlisted, pinned and hashed and the automated checks passed.

    This pathway never claims a human reviewed the data: human_review_performed is recorded as measured."""
    if not is_open_license_record(record):
        raise GovernanceError("Training blocked: aethrion-open-license-review-v1 record is required.")
    if record.get("model_id") != model_id:
        raise GovernanceError("Training blocked: governance model_id does not match the dataset.")
    if model_id not in OPEN_LICENSE_MODELS:
        raise GovernanceError(
            f"Training blocked: the open-license pathway does not cover '{model_id}' "
            "(speech, speaker and SAFE data stay first-party with human consent/safety review)."
        )
    if record.get("approval_status") != "approved":
        raise GovernanceError("Training blocked: open-license approval is not approved.")
    if record.get("owner_authorization_uri") != OWNER_AUTHORIZATION_URI:
        raise GovernanceError("Training blocked: record does not cite the owner's open-license authorization.")
    if type(record.get("human_review_performed")) is not bool:
        raise GovernanceError("Training blocked: human_review_performed must be recorded as a boolean.")
    checks = record.get("automated_checks")
    if not isinstance(checks, dict) or any(checks.get(name) is not True for name in OPEN_REQUIRED_CHECKS):
        raise GovernanceError("Training blocked: every automated open-license check must pass.")
    attribution = record.get("attribution_file")
    if not isinstance(attribution, str) or not attribution.strip():
        raise GovernanceError("Training blocked: an attribution file is required for open-license data.")
    try:
        stamp = datetime.fromisoformat(str(record.get("generated_at", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise GovernanceError("Training blocked: generated_at must be ISO-8601.") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise GovernanceError("Training blocked: generated_at must include a timezone.")
    sources = record.get("sources")
    if not isinstance(sources, list) or not sources:
        raise GovernanceError("Training blocked: at least one open-license source is required.")
    for source in sources:
        if not isinstance(source, dict):
            raise GovernanceError("Training blocked: each open-license source must be an object.")
        if source.get("license") not in OPEN_LICENSES:
            raise GovernanceError(
                f"Training blocked: license {source.get('license')!r} is not on the open-license allowlist."
            )
        uri = str(source.get("uri", ""))
        if not uri.startswith("https://"):
            raise GovernanceError("Training blocked: open-license source uri must be https.")
        for key in ("source_id", "revision", "sha256", "attribution"):
            value = source.get(key)
            if not isinstance(value, str) or not value.strip():
                raise GovernanceError(f"Training blocked: open-license source field {key} is required.")
        digest = source["sha256"].lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise GovernanceError("Training blocked: open-license source sha256 must be a 64-hex digest.")
    return record


def validate_governance_record(record: Any, *, model_id: str) -> dict[str, Any]:
    """Require explicit, timestamped human review and first-party origin attestation."""
    if is_open_license_record(record):
        return validate_open_license_record(record, model_id=model_id)
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise GovernanceError("Training blocked: aethrion-human-review-v1 governance record is required.")
    if record.get("model_id") != model_id:
        raise GovernanceError("Training blocked: governance model_id does not match the dataset.")
    if record.get("approval_status") != "approved":
        raise GovernanceError("Training blocked: human governance approval is not approved.")

    for key in ("author_role", "rights_holder_role", "reviewer_role", "evidence_uri"):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            raise GovernanceError(f"Training blocked: governance field {key} is required.")
    for key in (
        "authorship_attested", "first_party_origin_attested", "rights_attested",
        "source_rights_reviewed", "privacy_reviewed", "quality_reviewed",
    ):
        if record.get(key) is not True:
            raise GovernanceError(f"Training blocked: governance review {key} must be true.")

    reviewed_at = record.get("reviewed_at")
    if not isinstance(reviewed_at, str) or not reviewed_at.strip():
        raise GovernanceError("Training blocked: governance reviewed_at timestamp is required.")
    try:
        timestamp = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise GovernanceError("Training blocked: governance reviewed_at must be ISO-8601.") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise GovernanceError("Training blocked: governance reviewed_at must include a timezone.")

    if model_id in AUDIO_MODELS and record.get("speaker_consent_reviewed") is not True:
        raise GovernanceError("Training blocked: explicit speaker-consent review is required for audio.")
    if record.get("safety_reviewed") is not True:
        raise GovernanceError("Training blocked: every model dataset requires separate human safety review.")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an unapproved AETHRION human-review template.")
    parser.add_argument("--model", required=True, choices=(
        "base", "chat", "code", "vision", "image", "asr", "tts", "vocoder",
        "3d", "research", "document", "safety",
    ))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(review_template(args.model), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "approval_status": "pending"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
