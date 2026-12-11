import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from aethrion.train_family import MODEL_IDS, FamilyTrainingError, _resolve_output_dir, main, preflight_model, run_family


class FamilyTrainingOrchestratorTests(unittest.TestCase):
    def _empty_repo(self, root: Path):
        (root / "configs" / "specialists").mkdir(parents=True)
        (root / "data" / "processed").mkdir(parents=True)
        for model_id in MODEL_IDS:
            if model_id == "chat":
                (root / "configs" / "small.json").write_text(
                    '{"data_path":"data/processed/corpus.txt",'
                    '"tokenizer_path":"artifacts/tokenizer.json","output_dir":"artifacts"}',
                    encoding="utf-8",
                )
                (root / "data" / "processed" / "corpus_manifest.json").write_text(
                    '{"training_allowed":false}', encoding="utf-8"
                )
            else:
                (root / "configs" / "specialists" / f"{model_id}.json").write_text(
                    '{"model_id":"' + model_id + '","output_dir":"artifacts/models/' + model_id + '"}',
                    encoding="utf-8",
                )

    def test_family_contains_exactly_eleven_models(self):
        self.assertEqual(len(MODEL_IDS), 11)
        self.assertEqual(len(set(MODEL_IDS)), 11)

    def test_chat_preflight_fails_closed_without_approved_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._empty_repo(root)
            with self.assertRaises(Exception):
                preflight_model(root, "chat")

    def test_all_missing_specialist_manifests_are_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._empty_repo(root)
            report = run_family(root)
            self.assertEqual(report["model_count"], 11)
            self.assertEqual(report["ready_count"], 0)
            self.assertEqual(report["blocked_count"], 11)
            self.assertFalse(report["training_started"])
            self.assertEqual(report["released_count"], 0)

    def test_execute_does_not_call_trainers_when_data_gates_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._empty_repo(root)
            with patch("aethrion.train_family._run_forwarding_stop_signals") as run:
                report = run_family(root, execute=True)
            run.assert_not_called()
            self.assertEqual(report["blocked_count"], 11)
            self.assertFalse(report["training_started"])

    def test_execute_preflights_entire_selection_before_starting_any_trainer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def fake_preflight(repo, model_id):
                if model_id == "code":
                    raise FamilyTrainingError("code dataset is not approved")
                return {
                    "model_id": model_id,
                    "ready": True,
                    "command": ["python", "-m", "aethrion.train"],
                    "output_dir": "artifacts/models/chat",
                }

            with patch("aethrion.train_family.preflight_model", side_effect=fake_preflight), \
                 patch("aethrion.train_family._run_forwarding_stop_signals") as run:
                report = run_family(root, selected=["chat", "code"], execute=True)

            run.assert_not_called()
            self.assertFalse(report["training_started"])
            self.assertFalse(report["family_preflight_passed"])
            self.assertTrue(report["execution_blocked_by_family_preflight"])
            self.assertEqual(report["models"][0]["status"], "not_started_family_preflight_blocked")
            self.assertEqual(report["models"][1]["status"], "blocked")

    def test_execute_starts_trainers_only_after_all_preflights_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            events = []

            def fake_preflight(repo, model_id):
                events.append(("preflight", model_id))
                return {
                    "model_id": model_id,
                    "ready": True,
                    "command": ["python", "-m", f"aethrion.train_{model_id}"],
                    "output_dir": f"artifacts/models/{model_id}",
                }

            def fake_runner(command, cwd):
                events.append(("trainer", command[-1]))
                return type("Completed", (), {"returncode": 0})()

            with patch("aethrion.train_family.preflight_model", side_effect=fake_preflight), \
                 patch("aethrion.train_family._run_forwarding_stop_signals",
                       side_effect=fake_runner) as run:
                report = run_family(root, selected=["chat", "code"], execute=True)

            self.assertEqual(run.call_count, 2)
            self.assertEqual(events, [
                ("preflight", "chat"),
                ("preflight", "code"),
                ("trainer", "aethrion.train_chat"),
                ("trainer", "aethrion.train_code"),
            ])
            self.assertTrue(report["family_preflight_passed"])
            self.assertEqual(report["model_count"], 2)
            self.assertEqual(report["released_count"], 0)
            self.assertTrue(report["training_started"])

    def test_trainer_launch_os_error_is_reported_as_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def fake_preflight(repo, model_id):
                return {
                    "model_id": model_id,
                    "ready": True,
                    "command": ["missing-python", "-m", f"aethrion.train_{model_id}"],
                    "output_dir": f"artifacts/models/{model_id}",
                }

            def fake_runner(command, cwd):
                if command[-1] == "aethrion.train_chat":
                    raise FileNotFoundError("missing interpreter")
                return type("Completed", (), {"returncode": 1})()

            with patch("aethrion.train_family.preflight_model", side_effect=fake_preflight), \
                 patch("aethrion.train_family._run_forwarding_stop_signals",
                       side_effect=fake_runner) as run:
                report = run_family(root, selected=["chat", "code"], execute=True)

            self.assertEqual(run.call_count, 2)
            self.assertTrue(report["training_started"])
            self.assertEqual(report["model_count"], 2)
            self.assertEqual(report["blocked_count"], 1)
            self.assertEqual(report["ready_count"], 1)
            self.assertTrue(report["family_preflight_passed"])
            self.assertEqual(report["models"][0]["status"], "blocked")
            self.assertEqual(report["models"][0]["failure_stage"], "trainer_launch")
            self.assertIn("missing interpreter", report["models"][0]["reason"])
            self.assertEqual(report["models"][1]["status"], "training_failed_not_released")

    def test_one_blocked_model_prevents_partial_family_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            ready_plan = {
                "model_id": "chat",
                "ready": True,
                "command": ["python", "-m", "aethrion.train"],
                "checkpoint": "artifacts/checkpoint_last.pt",
                "output_dir": "artifacts",
            }
            with (
                patch("aethrion.train_family.preflight_model",
                      side_effect=[ready_plan, FamilyTrainingError("code data not approved")]) as preflight,
                patch("aethrion.train_family._run_forwarding_stop_signals") as run,
            ):
                report = run_family(tmp, selected=["chat", "code"], execute=True)
            self.assertEqual(preflight.call_count, 2)
            run.assert_not_called()
            self.assertEqual(report["ready_count"], 1)
            self.assertEqual(report["blocked_count"], 1)
            self.assertTrue(report["execution_blocked_by_family_preflight"])
            self.assertFalse(report["training_started"])
            self.assertEqual(
                report["models"][0]["status"],
                "not_started_family_preflight_blocked",
            )

    def test_unknown_or_duplicate_model_selection_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_family(tmp, selected=["chat", "chat"])
            with self.assertRaises(ValueError):
                run_family(tmp, selected=["external-model"])

    def test_explicit_empty_selection_is_rejected_instead_of_running_all_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("aethrion.train_family._run_forwarding_stop_signals") as run:
                with self.assertRaisesRegex(FamilyTrainingError, "empty model selection"):
                    run_family(tmp, selected=[], execute=True)
            run.assert_not_called()

    def test_malformed_selection_and_execution_options_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for selected in ("chat", [None], [1]):
                with self.subTest(selected=selected):
                    with self.assertRaises(FamilyTrainingError):
                        run_family(tmp, selected=selected)
            with self.assertRaisesRegex(FamilyTrainingError, "execute"):
                run_family(tmp, execute=1)
            with self.assertRaisesRegex(FamilyTrainingError, "python_executable"):
                run_family(tmp, python_executable="")

    def test_output_directory_must_be_explicit_and_non_root(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for invalid in ("", ".", "..", "../outside", str(root / "absolute")):
                with self.subTest(invalid=invalid):
                    with self.assertRaises(FamilyTrainingError):
                        _resolve_output_dir(root, invalid)

    def test_output_directory_rejects_symlink_escape(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = Path(folder).resolve()
            (root / "artifacts").symlink_to(Path(outside), target_is_directory=True)
            with self.assertRaisesRegex(FamilyTrainingError, "escapes"):
                _resolve_output_dir(root, "artifacts")

    def test_base_training_input_paths_reject_windows_and_dot_paths(self):
        from aethrion.train_family import _resolve_repo_input
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for invalid in (r"C:\\outside.txt", r"..\\outside.txt", "./inside.txt", "data//corpus.txt"):
                with self.subTest(invalid=invalid):
                    with self.assertRaises(FamilyTrainingError):
                        _resolve_repo_input(root, invalid, "data_path")

    def test_base_training_input_paths_require_existing_regular_files(self):
        from aethrion.train_family import _resolve_repo_input
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with self.assertRaisesRegex(FamilyTrainingError, "regular file"):
                _resolve_repo_input(root, "missing.txt", "data_path")
            valid = root / "inside.txt"
            valid.write_text("local", encoding="utf-8")
            self.assertEqual(_resolve_repo_input(root, "inside.txt", "data_path"), valid)

    def test_base_training_input_paths_reject_absolute_and_parent_paths(self):
        from aethrion.train_family import _resolve_repo_input
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for field in ("data_path", "tokenizer_path"):
                for invalid in ("", "../outside.txt", str(root / "outside.txt")):
                    with self.subTest(field=field, invalid=invalid):
                        with self.assertRaises(FamilyTrainingError):
                            _resolve_repo_input(root, invalid, field)

    def test_base_training_input_paths_reject_symlink_escape(self):
        from aethrion.train_family import _resolve_repo_input
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = Path(folder).resolve()
            (root / "external-data").symlink_to(Path(outside), target_is_directory=True)
            with self.assertRaisesRegex(FamilyTrainingError, "escapes"):
                _resolve_repo_input(root, "external-data/corpus.txt", "data_path")

    def test_base_training_input_paths_allow_repository_relative_files(self):
        from aethrion.train_family import _resolve_repo_input
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            corpus = root / "data/processed/corpus.txt"
            corpus.parent.mkdir(parents=True)
            corpus.write_text("approved local fixture", encoding="utf-8")
            self.assertEqual(_resolve_repo_input(root, "data/processed/corpus.txt", "data_path"), corpus)

    def test_valid_output_directory_is_resolved_inside_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            self.assertEqual(_resolve_output_dir(root, "artifacts/models/code"), root / "artifacts/models/code")

    def test_specialist_preflight_rejects_missing_output_dir_before_data_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "configs" / "specialists"
            config_dir.mkdir(parents=True)
            (config_dir / "code.json").write_text(
                '{"model_id":"code","model_config":{"vocab_size":256},"output_dir":""}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(FamilyTrainingError, "output_dir"):
                preflight_model(root, "code")

    def test_specialist_preflight_rejects_mismatched_model_id(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_dir = root / "configs" / "specialists"
            config_dir.mkdir(parents=True)
            (config_dir / "code.json").write_text(
                '{"model_id":"vision","model_config":{"vocab_size":256},"output_dir":"artifacts/models/code"}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(FamilyTrainingError, "model_id"):
                preflight_model(root, "code")

    def test_execute_reports_trainer_failure_instead_of_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            ready_plan = {
                "model_id": "code",
                "ready": True,
                "command": ["python", "-m", "aethrion.specialist_train"],
                "checkpoint": "artifacts/models/code/checkpoint_last.pt",
                "output_dir": "artifacts/models/code",
            }
            failed_process = type("Completed", (), {"returncode": 1})()
            with (
                patch("aethrion.train_family.preflight_model", return_value=ready_plan),
                patch("aethrion.train_family._run_forwarding_stop_signals",
                      return_value=failed_process),
            ):
                report = run_family(tmp, selected=["code"], execute=True)
            self.assertEqual(report["models"][0]["status"], "training_failed_not_released")
            self.assertEqual(report["execution_failed_count"], 1)
            self.assertTrue(report["training_started"])
            self.assertEqual(report["released_count"], 0)

    def test_cli_returns_nonzero_when_trainer_execution_failed(self):
        report = {"blocked_count": 0, "execution_failed_count": 1}
        with (
            patch("sys.argv", ["train_family", "--execute", "--models", "code"]),
            patch("aethrion.train_family.run_family", return_value=report),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(main(), 1)


    def test_cli_fails_when_trainer_exits_without_verified_report(self):
        from aethrion import train_family
        failed = {
            "blocked_count": 0,
            "execute_requested": True,
            "models": [{"model_id": "code", "status": "trainer_exited_without_verified_report"}],
        }
        with patch("aethrion.train_family.run_family", return_value=failed), patch(
            "sys.argv", ["train_family", "--execute", "--models", "code"]
        ):
            self.assertEqual(train_family.main(), 1)

    def test_cli_keeps_preflight_block_as_distinct_exit_code(self):
        from aethrion import train_family
        blocked = {"blocked_count": 1, "execute_requested": True, "models": []}
        with patch("aethrion.train_family.run_family", return_value=blocked), patch(
            "sys.argv", ["train_family", "--execute", "--models", "code"]
        ):
            self.assertEqual(train_family.main(), 2)


    def test_run_family_writes_hash_chained_session_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch("aethrion.train_family.preflight_model", side_effect=FamilyTrainingError("blocked")):
                report = run_family(root, selected=["code"])
            session_dir = root / "artifacts" / "sessions"
            snapshots = list(session_dir.glob("*.json"))
            journals = list(session_dir.glob("*.jsonl"))
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(len(journals), 1)
            from aethrion.session_journal import audit_session_artifacts
            audited = audit_session_artifacts(session_dir, snapshots[0].stem)
            self.assertTrue(audited["valid"])
            self.assertTrue(audited["snapshot_verified"])
            self.assertFalse(audited["reconstructed_session"]["automatic_resume"])
            self.assertEqual(report["blocked_count"], 1)

    def test_session_journal_records_execution_lifecycle(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plan = {"model_id":"code","ready":True,"command":["python","-m","trainer"],
                    "checkpoint":"artifacts/code.pt","output_dir":"artifacts/code"}
            completed = type("Completed", (), {"returncode": 0})()
            with patch("aethrion.train_family.preflight_model", return_value=plan), \\
                 patch("aethrion.train_family._run_forwarding_stop_signals", return_value=completed):
                run_family(root, selected=["code"], execute=True)
            journal = next((root / "artifacts" / "sessions").glob("*.jsonl"))
            from aethrion.session_journal import audit_session_journal
            audited = audit_session_journal(journal)
            self.assertTrue(audited["valid"])
            self.assertEqual(audited["event_count"], 5)
            self.assertEqual(audited["recovery"], "session_terminal")
            self.assertEqual(next(iter(audited["attempts"].values()))["state"], "terminal_recorded")


if __name__ == "__main__":
    unittest.main()
