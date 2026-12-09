import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODEL_IDS = {
    "chat", "code", "vision", "image", "asr", "tts",
    "3d", "research", "document", "safety", "vocoder",
}


class DatasetCandidateCoverageTests(unittest.TestCase):
    def test_every_model_has_a_candidate_or_internal_authoring_track(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "data" / "dataset_candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], "aethrion-dataset-candidate-register-v1")
        covered = {
            model_id
            for candidate in payload["candidates"]
            for model_id in candidate.get("model_ids", [])
        }
        self.assertEqual(covered, MODEL_IDS)

    def test_catalogue_never_implicitly_approves_or_downloads_data(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "data" / "dataset_candidates.json").read_text(encoding="utf-8"))
        self.assertIs(payload["training_approval_granted"], False)
        for candidate in payload["candidates"]:
            self.assertIs(candidate["training_allowed"], False)
            self.assertIs(candidate["downloaded"], False)

    def test_third_party_candidates_are_explicitly_prohibited(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "data" / "dataset_candidates.json").read_text(encoding="utf-8"))
        safe_track = [
            candidate for candidate in payload["candidates"]
            if candidate["id"] == "aethrion-safe-original-curated-v1"
        ]
        self.assertEqual(len(safe_track), 1)
        safe_track = safe_track[0]
        self.assertEqual(safe_track["review_status"], "authoring_and_independent_human_review_required")
        self.assertIs(safe_track["authoring_track_created"], False)
        self.assertIs(safe_track["independent_human_review_completed"], False)
        self.assertIs(safe_track["downloaded"], False)
        self.assertIs(safe_track["training_allowed"], False)

        third_party_candidates = [
            candidate for candidate in payload["candidates"]
            if candidate["id"] != "aethrion-safe-original-curated-v1"
        ]
        self.assertEqual(len(third_party_candidates), 14)
        for candidate in third_party_candidates:
            self.assertEqual(candidate["review_status"], "prohibited_by_first_party_only_policy")
            self.assertIs(candidate["owner_review_authorized"], False)
            self.assertIs(candidate["downloaded"], False)
            self.assertIs(candidate["training_allowed"], False)

    def test_project_training_authorization_does_not_accept_provider_terms(self):
        root = Path(__file__).resolve().parents[1]
        payload = json.loads((root / "data" / "dataset_candidates.json").read_text(encoding="utf-8"))
        approval = payload["owner_approval"]
        self.assertIs(approval["permits_training"], True)
        self.assertIs(approval["permits_third_party_dataset_training"], False)
        self.assertIs(approval["permits_accepting_provider_legal_terms"], False)
        self.assertIs(approval["permits_paid_acquisition"], False)
        self.assertIs(approval["permits_paid_compute"], False)


    def test_legacy_external_huggingface_import_command_fails_without_writing_data(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "must-not-be-created"
            result = subprocess.run(
                [
                    sys.executable, "-m", "aethrion.import_hf_dataset",
                    "--output-dir", str(output), "--max-records", "1",
                ],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("imports are disabled", result.stdout + result.stderr)
            self.assertFalse(output.exists(), "Disabled importer must not create an output directory")


if __name__ == "__main__":
    unittest.main()
