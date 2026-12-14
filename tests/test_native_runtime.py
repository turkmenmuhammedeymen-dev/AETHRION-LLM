import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from dataclasses import asdict

import torch

from aethrion.code_model import AETHRIONCodeLM, CodeModelConfig
from aethrion.native_registry import NativeModelUnavailable
from aethrion.native_runtime import NativeModelRuntime
from aethrion.tokenizer import ByteBPETokenizer


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NativeModelRuntimeTests(unittest.TestCase):
    def _released_code_model(self, root: Path):
        folder = root / "models"
        folder.mkdir()
        config = CodeModelConfig(
            vocab_size=256, block_size=16, n_layer=1, n_head=2, n_embd=16, dropout=0.0
        )
        model = AETHRIONCodeLM(config)
        checkpoint = folder / "code.pt"
        torch.save({
            "format": "aethrion-specialist-checkpoint-v2",
            "model_id": "code",
            "step": 3,
            "model_config": asdict(config),
            "model_state": model.state_dict(),
            "dataset_sha256": "a" * 64,
            "training_config": {"stage": "native-runtime-test-fixture"},
        }, checkpoint)
        tokenizer = ByteBPETokenizer()
        tokenizer.train("AETHRION native code model fixture. " * 8, vocab_size=256)
        tokenizer_path = folder / "tokenizer.json"
        tokenizer.save(tokenizer_path)
        training = folder / "training_report.json"
        training.write_text(json.dumps({
            "status": "training_complete_not_released",
            "model_id": "code", "dataset_sha256": "a" * 64,
            "checkpoint_sha256": digest(checkpoint),
            "release_status": "NOT_RELEASED"
        }), encoding="utf-8")
        review = folder / "release_review.txt"
        review.write_text("Synthetic runtime unit test review evidence.", encoding="utf-8")
        evaluation = folder / "evaluation_report.json"
        evaluation.write_text(json.dumps({
            "model_id": "code", "dataset_sha256": "a" * 64,
            "status": "approved_for_release",
            "checkpoint_sha256": digest(checkpoint),
            "quality_gate_passed": True, "safety_gate_passed": True,
            "human_reviewed": True, "independent_safety_review_attested": True,
            "reviewer": "unit-test-reviewer",
            "reviewer_role": "independent human safety reviewer",
            "safety_review_evidence_uri": "https://example.org/reviews/code",
            "owner_release_decision": {"owner": "project-owner", "decided_at": "2026-11-17T16:00:00Z"},
            "reviewed_at": "2026-11-17T16:00:00Z",
            "approval_evidence_path": "models/release_review.txt",
            "approval_evidence_sha256": digest(review),
            "benchmarks": {
                "unit_test_pass_rate": {"metric": "pass_rate", "direction": "max", "value": 1.0, "threshold": 0.95, "passed": True, "evidence": "Synthetic test fixture"},
                "security_regression": {"metric": "regression_count", "direction": "min", "value": 0.0, "threshold": 0.0, "passed": True, "evidence": "No regression in synthetic test fixture"}
            }
        }), encoding="utf-8")
        card = folder / "MODEL_CARD.md"
        card.write_text(
            "# AETHRION-CODE test fixture\\n\\n"
            "## Intended use\\nSynthetic tests\\n"
            "## Training data\\nSynthetic fixture\\n"
            "## Evaluation\\nUnit tests only\\n"
            "## Limitations\\nNo real code quality is claimed\\n",
            encoding="utf-8"
        )
        return {
            "architecture": "aethrion.code_model:AETHRIONCodeLM",
            "model_config": asdict(config),
            "checkpoint": "models/code.pt",
            "checkpoint_sha256": digest(checkpoint),
            "tokenizer": "models/tokenizer.json",
            "tokenizer_sha256": digest(tokenizer_path),
            "training_report": "models/training_report.json",
            "training_report_sha256": digest(training),
            "evaluation_report": "models/evaluation_report.json",
            "evaluation_report_sha256": digest(evaluation),
            "model_card": "models/MODEL_CARD.md",
            "model_card_sha256": digest(card),
            "dataset_sha256": "a" * 64,
            "release_approval": True,
            "quality_gate_passed": True,
            "safety_gate_passed": True,
            "status": "trained",
        }


    def test_vocoder_validates_mel_and_uses_native_vocoder_model(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        class FakeVocoder(torch.nn.Module):
            mel_bins = 80
            hop_length = 256

            def forward(self, mel):
                return torch.zeros((mel.size(0), mel.size(-1) * self.hop_length), device=mel.device)

        runtime = NativeModelRuntime.__new__(NativeModelRuntime)
        runtime.device = torch.device("cpu")
        runtime.registry = SimpleNamespace(
            resolve=lambda _: SimpleNamespace(model_config={"mel_bins": 80})
        )
        runtime.model = lambda model_id: FakeVocoder() if model_id == "vocoder" else None
        runtime.processor = lambda model_id: {"sample_rate": 16000}
        with patch("aethrion.audio_features.write_wav", side_effect=lambda path, waveform, rate: Path(path)) as writer:
            output = runtime.vocode_mel([[0.0] * 80 for _ in range(5)])
        self.assertTrue(str(output).endswith(".wav"))
        self.assertEqual(writer.call_args.args[2], 16000)

    def test_vocoder_rejects_invalid_mel_before_loading_model(self):
        from types import SimpleNamespace

        runtime = NativeModelRuntime.__new__(NativeModelRuntime)
        runtime.device = torch.device("cpu")
        runtime.registry = SimpleNamespace(
            resolve=lambda _: SimpleNamespace(model_config={"mel_bins": 80})
        )
        runtime.model = lambda _: self.fail("invalid mel must be rejected before model load")
        with self.assertRaises(ValueError):
            runtime.vocode_mel([[float("nan")] * 80])
        with self.assertRaises(ValueError):
            runtime.vocode_mel([[0.0] * 79])
        with self.assertRaises(ValueError):
            runtime.vocode_mel([[True] * 80])

    def test_released_local_code_checkpoint_loads_and_generates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = self._released_code_model(root)
            manifest_dir = root / "models"
            manifest_dir.mkdir(exist_ok=True)
            (manifest_dir / "manifest.json").write_text(json.dumps({
                "format": "aethrion-native-model-family-v1",
                "execution_policy": "local_only",
                "models": {"code": entry},
            }), encoding="utf-8")
            runtime = NativeModelRuntime(root)
            result = runtime.generate_text("code", "write a function", max_new_tokens=2)
            self.assertEqual(result["model"], "AETHRION-CODE")
            self.assertIsInstance(result["text"], str)
            self.assertEqual(runtime.status()["code"], "ready")

    def _untrained_runtime(self, root: Path) -> NativeModelRuntime:
        folder = root / "models"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "manifest.json").write_text(json.dumps({
            "format": "aethrion-native-model-family-v1",
            "execution_policy": "local_only",
            "models": {
                "chat": {
                    "architecture": "aethrion.model:AETHRIONLM",
                    "status": "not_trained",
                },
                "code": {
                    "architecture": "aethrion.code_model:AETHRIONCodeLM",
                    "status": "not_trained",
                },
            },
        }), encoding="utf-8")
        return NativeModelRuntime(root)

    def test_generate_text_rejects_invalid_sampling_parameters_before_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            invalid = [
                {"max_new_tokens": True},
                {"max_new_tokens": 1.5},
                {"temperature": float("nan")},
                {"temperature": float("inf")},
                {"temperature": 0},
                {"top_k": True},
                {"top_k": 0},
                {"top_k": 1.5},
                {"top_p": float("nan")},
                {"top_p": 0},
                {"top_p": 1.1},
            ]
            for options in invalid:
                with self.subTest(options=options):
                    with self.assertRaises(ValueError):
                        runtime.generate_text("code", "prompt", **options)
            self.assertEqual(runtime._models, {})

    def test_generate_text_rejects_empty_prompt_before_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            with self.assertRaises(ValueError):
                runtime.generate_text("chat", "   ")
            self.assertEqual(runtime._models, {})

    def test_handle_does_not_coerce_invalid_text_sampling_options(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            invalid_options = [
                {"max_new_tokens": 2.5},
                {"max_new_tokens": "2"},
                {"temperature": True},
                {"top_p": "0.9"},
            ]
            for options in invalid_options:
                with self.subTest(options=options):
                    request = SimpleNamespace(prompt="prompt", options=options)
                    with self.assertRaises(ValueError):
                        runtime.handle("code", request)
            self.assertEqual(runtime._models, {})

    def test_handle_rejects_invalid_inference_steps_before_loading(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            for steps in (True, 2.5, "10", 1, 101):
                with self.subTest(steps=steps):
                    request = SimpleNamespace(prompt="prompt", options={"inference_steps": steps})
                    with self.assertRaises(ValueError):
                        runtime.handle("image", request)
            self.assertEqual(runtime._models, {})

    def test_handle_rejects_non_object_options(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            request = SimpleNamespace(prompt="prompt", options=["unexpected"])
            with self.assertRaises(ValueError):
                runtime.handle("code", request)
            self.assertEqual(runtime._models, {})

    def test_research_top_k_rejects_bool_and_non_integer_before_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = self._untrained_runtime(Path(directory))
            for top_k in (True, 1.5, "5", 0, 21):
                with self.subTest(top_k=top_k):
                    with self.assertRaises(ValueError):
                        runtime.search_research("query", top_k=top_k)
            self.assertEqual(runtime._models, {})

    def test_untrained_model_is_not_loaded_or_substituted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "models"
            folder.mkdir()
            (folder / "manifest.json").write_text(json.dumps({
                "format": "aethrion-native-model-family-v1",
                "execution_policy": "local_only",
                "models": {"code": {
                    "architecture": "aethrion.code_model:AETHRIONCodeLM",
                    "model_config": asdict(CodeModelConfig(
                        vocab_size=256, block_size=16, n_layer=1, n_head=2, n_embd=16, dropout=0
                    )),
                    "checkpoint": "models/code.pt",
                    "tokenizer": "models/tokenizer.json",
                    "status": "not_trained",
                }},
            }), encoding="utf-8")
            runtime = NativeModelRuntime(root)
            self.assertEqual(runtime.status()["code"], "not_trained")
            with self.assertRaises(NativeModelUnavailable):
                runtime.model("code")


if __name__ == "__main__":
    unittest.main()
