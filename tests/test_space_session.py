import json, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aethrion import space_session as ss, artifact_sync as s
from tests.test_artifact_sync import Fake, ENV

class SessionTests(unittest.TestCase):
    def _run_session(self, *args, **kwargs):
        # The fake Hub client requires the same explicit private-repo setting
        # that production receives from the Space environment.
        kwargs.setdefault("environ", ENV)
        return ss.run_session(*args, **kwargs)

    def _config(self, root, model, output_dir, *, config_model=None):
        path = (Path(root) / "configs" / ("small.json" if model == "chat" else f"specialists/{model}.json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"model_id": config_model or model, "output_dir": output_dir}),
            encoding="utf-8",
        )

    def test_gate_failure_pushes_nothing_and_never_releases(self):
        with tempfile.TemporaryDirectory() as d:
            self._config(d, "chat", "artifacts")
            r = self._run_session("chat", 10, root=d, api=Fake(), environ=ENV,
                               runner=lambda *a, **k: SimpleNamespace(returncode=2, stdout="", stderr="gate closed"))
            self.assertFalse(r["trainer_ok"]); self.assertEqual(r["pushed"], []); self.assertFalse(r["released"])

    def test_failed_session_does_not_reuse_stale_success_report_and_keeps_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            self._config(d, "chat", "artifacts")
            output = Path(d, "artifacts")
            output.mkdir(parents=True, exist_ok=True)
            (output / "training_report.json").write_text(
                json.dumps({"status": "training_complete_not_released", "steps": 2500}),
                encoding="utf-8",
            )
            r = self._run_session(
                "chat", 10, root=d, api=Fake(), environ=ENV,
                runner=lambda *a, **k: SimpleNamespace(
                    returncode=1, stdout="child stdout failure", stderr="child stderr traceback"
                ),
            )
            self.assertFalse(r["trainer_ok"])
            self.assertEqual(r["progress"]["status"], "training_failed_not_released")
            self.assertIsNone(r["progress"]["step"])
            self.assertFalse(r["progress"]["complete"])
            self.assertEqual(r["pushed"], [])
            self.assertIn("child stdout failure", r["trainer_tail"])
            self.assertIn("child stderr traceback", r["trainer_tail"])

    def test_success_pushes_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            self._config(d, "chat", "artifacts")
            def run(cmd, **k):
                p = Path(d, "artifacts"); p.mkdir(parents=True, exist_ok=True); (p / "checkpoint_last.pt").write_bytes(b"x")
                return SimpleNamespace(returncode=0, stdout="done", stderr="")
            r = self._run_session("chat", 10, root=d, api=Fake(), environ=ENV, runner=run)
            self.assertEqual(r["pushed"], ["checkpoint_last.pt"]); self.assertFalse(r["released"])
    def test_specialist_uses_its_configured_output_directory(self):
        with tempfile.TemporaryDirectory() as d:
            self._config(d, "code", "artifacts/models/code")
            def run(cmd, **k):
                p = Path(d, "artifacts", "models", "code")
                p.mkdir(parents=True, exist_ok=True)
                (p / "checkpoint_last.pt").write_bytes(b"code-checkpoint")
                return SimpleNamespace(returncode=0, stdout="done", stderr="")
            r = self._run_session("code", 5, root=d, api=Fake(), environ=ENV, runner=run)
            self.assertEqual(r["pushed"], ["checkpoint_last.pt"])

    def test_invalid_or_missing_config_fails_before_sync(self):
        with tempfile.TemporaryDirectory() as d:
            with patch("aethrion.space_session.artifact_sync.pull_model_artifacts") as pull:
                with self.assertRaises(s.ArtifactSyncError):
                    self._run_session("chat", 5, root=d, api=Fake(), environ=ENV, runner=lambda *a, **k: None)
                pull.assert_not_called()

    def test_legacy_base_identifier_is_rejected_before_artifact_download(self):
        with patch("aethrion.space_session.artifact_sync.pull_model_artifacts") as pull:
            with self.assertRaisesRegex(s.ArtifactSyncError, "unsupported training model"):
                self._run_session("base", 5, api=Fake(), environ=ENV)
            pull.assert_not_called()

    def test_specialist_config_model_mismatch_is_rejected_before_download(self):
        with tempfile.TemporaryDirectory() as d:
            # The selected model determines the config filename; its contents
            # deliberately claim a different model to exercise the mismatch guard.
            self._config(d, "code", "artifacts/models/code", config_model="vision")
            with patch("aethrion.space_session.artifact_sync.pull_model_artifacts") as pull:
                with self.assertRaisesRegex(s.ArtifactSyncError, "does not match"):
                    self._run_session("code", 5, root=d, api=Fake(), environ=ENV)
                pull.assert_not_called()

    def test_validation(self):
        for m, n in (("evil", 5), ("chat", 0), ("chat", 99999), ("chat", True)):
            with self.assertRaises((s.ArtifactSyncError, ValueError)):
                self._run_session(m, n, api=Fake(), environ=ENV)

if __name__ == "__main__": unittest.main()


class ChatPrepareTests(unittest.TestCase):
    def test_failed_base_preparation_trains_nothing(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d, "configs"); cfg.mkdir()
            (cfg / "small.json").write_text(json.dumps({"output_dir": "artifacts"}), encoding="utf-8")
            called = []
            with patch("aethrion.space_session.subprocess.run",
                       return_value=SimpleNamespace(returncode=1, stdout="", stderr="no hmac key")):
                r = ss.run_session("chat", 5, root=d, api=Fake(), environ=ENV, prepare_chat=True,
                                   runner=lambda *a, **k: called.append(1))
            self.assertFalse(r["trainer_ok"]); self.assertEqual(called, []); self.assertFalse(r["released"])
            self.assertEqual(r["progress"]["status"], "base_preparation_failed")


def test_authored_base_sources_meet_corpus_gate():
    import json as j
    from pathlib import Path
    base = Path(__file__).resolve().parents[1] / "data" / "authored" / "base"
    texts, groups = [], 0
    for f in sorted(base.glob("*.jsonl")):
        recs = [j.loads(l)["text"] for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert recs; groups += 1; texts += recs
    assert groups >= 20 and len(texts) >= 500 and len(set(texts)) == len(texts)


def test_read_progress_falls_back_to_base_progress_json(tmp_path):
    (tmp_path / "progress.json").write_text('{"status": "interrupted", "step": 249}', encoding="utf-8")
    p = ss.read_progress(tmp_path)
    assert p["status"] == "training_interrupted_not_released" and p["step"] == 250 and not p["complete"]


class ChatCompletedTests(unittest.TestCase):
    def _setup(self, d, step=9, corpus=b"hello corpus", report_hash=None):
        import hashlib
        root = Path(d)
        (root / "data").mkdir(parents=True)
        (root / "data" / "c.txt").write_bytes(corpus)
        out = root / "artifacts"; out.mkdir()
        (out / "checkpoint_last.pt").write_bytes(b"x")
        (out / "training_report.json").write_text(json.dumps({
            "status": "training_complete_not_released", "step": step,
            "dataset_sha256": report_hash or hashlib.sha256(b"hello corpus").hexdigest()}), encoding="utf-8")
        return root, out, {"max_steps": 10, "data_path": "data/c.txt"}

    def test_complete_chat_is_skipped_only_when_corpus_and_steps_match(self):
        with tempfile.TemporaryDirectory() as d:
            root, out, cfg = self._setup(d)
            self.assertTrue(ss._chat_completed_for_current_data(out, cfg, root))
    def test_changed_corpus_or_steps_is_not_complete(self):
        with tempfile.TemporaryDirectory() as d:
            root, out, cfg = self._setup(d, report_hash="0" * 64)
            self.assertFalse(ss._chat_completed_for_current_data(out, cfg, root))
        with tempfile.TemporaryDirectory() as d:
            root, out, cfg = self._setup(d, step=4)
            self.assertFalse(ss._chat_completed_for_current_data(out, cfg, root))
    def test_data_path_outside_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root, out, cfg = self._setup(d)
            cfg["data_path"] = "../../etc/hostname"
            self.assertFalse(ss._chat_completed_for_current_data(out, cfg, root))
