import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.benchmark_runner import MODEL_IDS, build_report
from tools.audit_checkpoint_hashes import audit


class SharedBenchmarkRunnerTests(unittest.TestCase):
    def test_report_covers_all_eleven_models_without_claiming_independence(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "predictions.jsonl"
            rows = [{"model_id": model, "task": "smoke", "expected": "ok",
                     "actual": "ok", "latency_ms": 10} for model in MODEL_IDS]
            source.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
            report = build_report(source)
            self.assertTrue(report["complete_coverage"])
            self.assertEqual(report["model_count"], 11)
            self.assertFalse(report["independent_evaluation"])
            self.assertFalse(report["release_approval"])
            self.assertEqual(report["models"]["chat"]["exact_match_rate"], 1.0)


class CheckpointHashAuditTests(unittest.TestCase):
    def test_hash_audit_verifies_actual_bytes_against_sidecar(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "chat"
            model.mkdir()
            checkpoint = model / "checkpoint_last.pt"
            checkpoint.write_bytes(b"checkpoint fixture")
            digest = hashlib.sha256(b"checkpoint fixture").hexdigest()
            (model / "checkpoint_last.pt.sha256").write_text(digest + "  checkpoint_last.pt\n", encoding="utf-8")
            report = audit(root)
            self.assertEqual(report["verified_count"], 1)
            self.assertEqual(report["issues_count"], 0)
            self.assertEqual(report["checkpoints"][0]["sha256"], digest)

    def test_hash_audit_reports_mismatch_without_repairing_sidecar(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "chat"
            model.mkdir()
            checkpoint = model / "checkpoint_last.pt"
            checkpoint.write_bytes(b"real bytes")
            sidecar = model / "checkpoint_last.pt.sha256"
            sidecar.write_text("0" * 64 + "\n", encoding="utf-8")
            report = audit(root)
            self.assertIn("sidecar_mismatch", report["checkpoints"][0]["status"])
            self.assertEqual(sidecar.read_text(encoding="utf-8"), "0" * 64 + "\n")


if __name__ == "__main__":
    unittest.main()
