import unittest

from aethrion.data_governance import (
    GovernanceError,
    review_template,
    validate_governance_record,
)


def approved_record(model_id="base"):
    record = review_template(model_id)
    record.update({
        "approval_status": "approved",
        "author_role": "project contributor",
        "authorship_attested": True,
        "first_party_origin_attested": True,
        "rights_holder_role": "project contributor",
        "rights_attested": True,
        "source_rights_reviewed": True,
        "privacy_reviewed": True,
        "quality_reviewed": True,
        "reviewer_role": "independent human reviewer",
        "reviewed_at": "2026-11-18T10:00:00+03:00",
        "evidence_uri": "review-record://dataset-001",
        "safety_reviewed": True,
    })
    return record


class DatasetGovernanceTests(unittest.TestCase):
    def test_template_is_never_approved(self):
        template = review_template("base")
        self.assertEqual(template["approval_status"], "pending")
        self.assertFalse(template["authorship_attested"])
        self.assertFalse(template["first_party_origin_attested"])
        with self.assertRaisesRegex(GovernanceError, "not approved"):
            validate_governance_record(template, model_id="base")

    def test_complete_timestamped_human_review_is_accepted(self):
        record = approved_record()
        self.assertEqual(validate_governance_record(record, model_id="base"), record)

    def test_model_identity_must_match(self):
        with self.assertRaisesRegex(GovernanceError, "model_id"):
            validate_governance_record(approved_record("code"), model_id="base")

    def test_missing_authorship_attestation_blocks(self):
        record = approved_record()
        record["authorship_attested"] = False
        with self.assertRaisesRegex(GovernanceError, "authorship_attested"):
            validate_governance_record(record, model_id="base")

    def test_missing_first_party_origin_attestation_blocks(self):
        record = approved_record()
        record["first_party_origin_attested"] = False
        with self.assertRaisesRegex(GovernanceError, "first_party_origin_attested"):
            validate_governance_record(record, model_id="base")

    def test_timezone_is_required(self):
        record = approved_record()
        record["reviewed_at"] = "2026-11-18T10:00:00"
        with self.assertRaisesRegex(GovernanceError, "timezone"):
            validate_governance_record(record, model_id="base")

    def test_audio_requires_speaker_consent_review(self):
        record = approved_record("asr")
        with self.assertRaisesRegex(GovernanceError, "speaker-consent"):
            validate_governance_record(record, model_id="asr")
        record["speaker_consent_reviewed"] = True
        validate_governance_record(record, model_id="asr")

    def test_every_model_requires_separate_safety_review(self):
        model_ids = (
            "base", "chat", "code", "vision", "image", "asr",
            "tts", "vocoder", "3d", "research", "document", "safety",
        )
        for model_id in model_ids:
            record = approved_record(model_id)
            if model_id in {"asr", "tts", "vocoder"}:
                record["speaker_consent_reviewed"] = True
            record["safety_reviewed"] = False
            with (
                self.subTest(model_id=model_id),
                self.assertRaisesRegex(GovernanceError, "every model dataset"),
            ):
                validate_governance_record(record, model_id=model_id)

    def test_safe_requires_separate_safety_review(self):
        record = approved_record("safety")
        record["safety_reviewed"] = False
        with self.assertRaisesRegex(GovernanceError, "every model dataset"):
            validate_governance_record(record, model_id="safety")
        record["safety_reviewed"] = True
        validate_governance_record(record, model_id="safety")


if __name__ == "__main__":
    unittest.main()


class OpenLicensePathwayTests(unittest.TestCase):
    def record(self, **over):
        from aethrion.data_governance import OPEN_SCHEMA, OWNER_AUTHORIZATION_URI
        base = {
            "schema": OPEN_SCHEMA, "model_id": "base", "approval_status": "approved",
            "owner_authorization_uri": OWNER_AUTHORIZATION_URI, "human_review_performed": False,
            "automated_checks": {k: True for k in (
                "license_allowlist_verified", "revision_pinned", "content_hash_recorded",
                "deduplicated", "privacy_filtered", "split_source_disjoint")},
            "attribution_file": "ATTRIBUTION.md", "generated_at": "2026-12-11T12:00:00+00:00",
            "sources": [{"source_id": "trwiki", "uri": "https://huggingface.co/datasets/wikimedia/wikipedia",
                         "license": "CC-BY-SA-4.0", "revision": "b04c8d1", "sha256": "a" * 64,
                         "attribution": "Wikipedia contributors"}],
        }
        base.update(over)
        return base

    def test_valid_open_record_passes_without_claiming_human_review(self):
        from aethrion.data_governance import validate_governance_record
        rec = self.record()
        self.assertIs(validate_governance_record(rec, model_id="base"), rec)
        self.assertIs(rec["human_review_performed"], False)

    def test_blocks_non_allowlisted_license_and_missing_evidence(self):
        from aethrion.data_governance import GovernanceError, validate_governance_record
        bad_sources = [
            {"license": "CC-BY-NC-4.0"}, {"license": "Proprietary"}, {"sha256": "xyz"},
            {"uri": "http://insecure.example/x"}, {"revision": ""},
        ]
        for patch in bad_sources:
            rec = self.record()
            rec["sources"][0].update(patch)
            with self.assertRaises(GovernanceError, msg=str(patch)):
                validate_governance_record(rec, model_id="base")

    def test_blocks_audio_safety_failed_checks_and_wrong_authorization(self):
        from aethrion.data_governance import GovernanceError, validate_governance_record
        for model in ("asr", "tts", "vocoder", "safety"):
            with self.assertRaises(GovernanceError):
                validate_governance_record(self.record(model_id=model), model_id=model)
        rec = self.record(); rec["automated_checks"]["privacy_filtered"] = False
        with self.assertRaises(GovernanceError):
            validate_governance_record(rec, model_id="base")
        with self.assertRaises(GovernanceError):
            validate_governance_record(self.record(owner_authorization_uri="https://evil.example/x"), model_id="base")
        with self.assertRaises(GovernanceError):
            validate_governance_record(self.record(approval_status="pending"), model_id="base")
        with self.assertRaises(GovernanceError):
            validate_governance_record(self.record(), model_id="chat")  # model_id mismatch
