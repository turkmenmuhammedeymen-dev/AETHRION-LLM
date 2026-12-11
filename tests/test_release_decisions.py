import sys
import unittest

from ci import release_models as rm
from ci.release_models import validate_independent_safety_review


class IndependentSafetyReviewTests(unittest.TestCase):
    def valid_review(self):
        return {
            "safety_reviewed": True,
            "model_id": "safety",
            "reviewer": "Independent Reviewer",
            "reviewer_role": "independent human safety reviewer",
            "reviewed_at": "2026-12-11T12:00:00+03:00",
            "evidence_uri": "https://example.org/reviews/safety",
        }

    def test_accepts_complete_independent_review_attestation(self):
        review = self.valid_review()
        result = validate_independent_safety_review(review, owner="Project Owner", model="safety")
        self.assertEqual(result["reviewer"], "Independent Reviewer")
        self.assertEqual(result["reviewed_at"], "2026-12-11T12:00:00+03:00")

    def test_missing_review_blocks(self):
        with self.assertRaisesRegex(ValueError, "record is required"):
            validate_independent_safety_review(None, owner="Project Owner", model="safety")

    def test_owner_cannot_be_independent_reviewer(self):
        review = self.valid_review()
        review["reviewer"] = "Project Owner"
        with self.assertRaisesRegex(ValueError, "cannot serve"):
            validate_independent_safety_review(review, owner="Project Owner", model="safety")

    def test_reviewer_role_must_claim_independence_and_human_review(self):
        review = self.valid_review()
        review["reviewer_role"] = "project owner"
        with self.assertRaisesRegex(ValueError, "independent human"):
            validate_independent_safety_review(review, owner="Project Owner", model="safety")

    def test_review_must_cover_exact_model(self):
        review = self.valid_review()
        review["model_id"] = "chat"
        with self.assertRaisesRegex(ValueError, "cover this model"):
            validate_independent_safety_review(review, owner="Project Owner", model="safety")

    def test_timezone_is_required(self):
        review = self.valid_review()
        review["reviewed_at"] = "2026-12-11T12:00:00"
        with self.assertRaisesRegex(ValueError, "include a timezone"):
            validate_independent_safety_review(review, owner="Project Owner", model="safety")

    def test_evidence_must_be_https(self):
        review = self.valid_review()
        review["evidence_uri"] = "http://example.org/reviews/safety"
        with self.assertRaisesRegex(ValueError, "HTTPS URL"):
            validate_independent_safety_review(review, owner="Project Owner", model="safety")


if __name__ == "__main__":
    unittest.main()

def test_missing_decisions_file_fails_with_actionable_message(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "decisions.json"
    monkeypatch.setattr(sys, "argv", ["release_models.py", "--decisions", str(missing)])
    assert rm.main() == 2
    assert "Release decisions file not found" in capsys.readouterr().err
