import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ci import release_models as rm  # noqa: E402


def _independent_review(model):
    return {
        "safety_reviewed": True, "model_id": model,
        "reviewer": "Independent Reviewer",
        "reviewer_role": "independent human safety reviewer",
        "reviewed_at": "2026-12-11T12:00:00+03:00",
        "evidence_uri": "https://example.org/reviews/" + model,
    }

def _fake_pull(tmp_dataset_sha):
    def pull(model, out, api=None, environ=None):
        out = Path(out); out.mkdir(parents=True, exist_ok=True)
        (out / "checkpoint_last.pt").write_bytes(b"weights-" + model.encode())
        sha = hashlib.sha256((out / "checkpoint_last.pt").read_bytes()).hexdigest()
        (out / "checkpoint_last.pt.sha256").write_text(sha)
        (out / "training_report.json").write_text(json.dumps({
            "status": "training_complete_not_released", "model_id": model,
            "dataset_sha256": tmp_dataset_sha, "checkpoint_sha256": sha}))
        return ["checkpoint_last.pt", "checkpoint_last.pt.sha256", "training_report.json"]
    return pull


def _setup(tmp_path, monkeypatch, metrics):
    # These are orchestration unit tests, not a production dataset approval.
    # Stub validation so real repository manifests remain fail-closed.
    from aethrion import specialist_data

    approval = {
        "dataset_sha256": "a" * 64,
        "sample_count": 100,
        "split_counts": {"train": 70, "validation": 15, "test": 15},
    }
    monkeypatch.setattr(specialist_data, "validate_specialist_dataset", lambda *a, **k: approval)
    monkeypatch.setattr("aethrion.artifact_sync.pull_model_artifacts", _fake_pull(approval["dataset_sha256"]))
    monkeypatch.setattr("aethrion.specialist_eval.evaluate_specialist",
                        lambda *a, **k: {"training_complete": True, "task_metrics": metrics, "test_loss": 1.0,
                                         "untrained_baseline_test_loss": 3.0})
    manifest = tmp_path / "manifest.json"
    shutil.copyfile(ROOT / "models/manifest.json", manifest)
    return manifest

def test_release_requires_all_measured_benchmarks_and_thresholds(tmp_path, monkeypatch):
    manifest = _setup(tmp_path, monkeypatch, {"false_negative_rate": 0.2, "calibration_ece": 0.05})
    decisions = {"owner": "Owner", "models": {
        "safety": {"karar": "yayin", "esikler": {"false_negative_rate": 0.1, "calibration_ece": 0.1}, "independent_safety_review": _independent_review("safety")},
        "code": {"karar": "yayin", "esikler": {}, "independent_safety_review": _independent_review("code")}, "asr": {"karar": "hayir"}}}
    out = rm.release(decisions, api=None, stage=tmp_path / "stage", manifest_path=manifest)
    assert out["safety"].startswith("NOT released") and "false_negative_rate" in out["safety"]
    assert out["code"].startswith("NOT released: required benchmarks")
    assert out["asr"] == "owner decision: not released"
    assert json.loads(manifest.read_text())["models"]["safety"]["status"] == "training_complete_not_released"


def test_released_model_passes_native_registry(tmp_path, monkeypatch):
    manifest = _setup(tmp_path, monkeypatch, {"false_negative_rate": 0.05, "calibration_ece": 0.05})
    decisions = {"owner": "Owner", "models": {
        "safety": {"karar": "yayin", "esikler": {"false_negative_rate": 0.1, "calibration_ece": 0.1}, "independent_safety_review": _independent_review("safety")}}}
    stage = tmp_path / "stage"
    assert rm.release(decisions, api=None, stage=stage, manifest_path=manifest) == {"safety": "released"}
    tok = json.loads(manifest.read_text())["models"]["safety"]["tokenizer"]
    tokenizer_fixture = b'{"test_fixture":"synthetic tokenizer for registry unit test"}\\n'
    (stage / tok).parent.mkdir(parents=True, exist_ok=True)
    (stage / tok).write_bytes(tokenizer_fixture)
    payload = json.loads(manifest.read_text())
    payload["models"]["safety"]["tokenizer_sha256"] = hashlib.sha256(tokenizer_fixture).hexdigest()
    manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    (stage / "models").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest, stage / "models/manifest.json")
    from aethrion.native_registry import NativeModelRegistry
    assert NativeModelRegistry(stage, "models/manifest.json").status("safety") == "ready"
