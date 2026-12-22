import json
import unittest
from pathlib import Path

from aethrion.data_governance import OPEN_LICENSES

ROOT = Path(__file__).resolve().parents[1]


class OpenLicenseSourceRegisterTests(unittest.TestCase):
    def setUp(self):
        self.reg = json.loads((ROOT / "data" / "open_license_sources.json").read_text(encoding="utf-8"))

    def test_accepted_candidates_use_allowlisted_licenses_and_are_not_downloaded(self):
        ids = set()
        for c in self.reg["accepted_candidates"]:
            self.assertNotIn(c["id"], ids)
            ids.add(c["id"])
            self.assertIn(c["declared_license"], OPEN_LICENSES, c["id"])
            self.assertFalse(c["downloaded"], c["id"])
            self.assertFalse(c["training_allowed"], c["id"])
            self.assertTrue(c["model_ids"], c["id"])
            self.assertTrue(set(c["model_ids"]) <= {"base", "chat", "code", "research", "document", "vision", "image"}, c["id"])

    def test_rejected_sources_have_reasons_and_are_not_accepted(self):
        accepted = {c["repo_id"] for c in self.reg["accepted_candidates"]}
        for r in self.reg["rejected"]:
            self.assertTrue(r["reason"].strip(), r["id"])
            self.assertNotIn(r["repo_id"], accepted)

    def test_speech_and_safe_stay_off_the_open_pathway(self):
        covered = {m for c in self.reg["accepted_candidates"] for m in c["model_ids"]}
        for m in ("asr", "tts", "vocoder", "safe"):
            self.assertNotIn(m, covered)


if __name__ == "__main__":
    unittest.main()
