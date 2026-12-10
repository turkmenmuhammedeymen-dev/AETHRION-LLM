import json

import pytest

from aethrion.train import write_base_training_report
from ci.audit_and_evaluate import validate_training_report_binding


def test_new_base_run_replaces_stale_completion_report(tmp_path):
    old = {
        "status": "training_complete_not_released",
        "model_id": "chat",
        "step": 2999,
        "checkpoint_sha256": "a" * 64,
    }
    (tmp_path / "training_report.json").write_text(json.dumps(old), encoding="utf-8")

    report = write_base_training_report(
        tmp_path,
        status="training_in_progress_not_released",
        step=-1,
        data_hash="d" * 64,
        split_hashes={"train": "1" * 64, "validation": "2" * 64, "test": "3" * 64},
        tokenizer_hash="b" * 64,
        tokenizer_provenance_hash="c" * 64,
        checkpoint_hash=None,
        model_config={"vocab_size": 256},
        metrics={},
        device="cpu",
    )

    stored = json.loads((tmp_path / "training_report.json").read_text(encoding="utf-8"))
    assert stored == report
    assert stored["status"] == "training_in_progress_not_released"
    assert stored["checkpoint_sha256"] is None
    assert stored["release_status"] == "NOT_RELEASED"


def test_completed_report_must_match_current_checkpoint():
    report = {
        "model_id": "chat",
        "status": "training_complete_not_released",
        "checkpoint_sha256": "a" * 64,
    }
    with pytest.raises(ValueError, match="checkpoint SHA-256"):
        validate_training_report_binding("chat", report, "b" * 64)


def test_completed_report_cannot_conflict_with_interrupted_progress():
    report = {
        "model_id": "chat",
        "status": "training_complete_not_released",
        "step": 2999,
        "checkpoint_sha256": "a" * 64,
    }
    with pytest.raises(ValueError, match="non-completed progress"):
        validate_training_report_binding(
            "chat", report, "a" * 64,
            progress={"status": "interrupted", "step": 199},
        )


def test_tokenizer_report_must_match_current_provenance():
    report = {
        "model_id": "chat",
        "status": "training_interrupted_not_released",
        "tokenizer_sha256": "a" * 64,
    }
    with pytest.raises(ValueError, match="tokenizer provenance"):
        validate_training_report_binding(
            "chat", report, "b" * 64,
            tokenizer_sha256="c" * 64,
            tokenizer_provenance={"tokenizer_sha256": "c" * 64},
        )


def test_matching_interrupted_bundle_is_valid_but_not_a_release():
    report = {
        "model_id": "chat",
        "status": "training_interrupted_not_released",
        "checkpoint_sha256": "a" * 64,
        "tokenizer_sha256": "c" * 64,
    }
    assert validate_training_report_binding(
        "chat", report, "a" * 64,
        progress={"status": "interrupted", "step": 199},
        tokenizer_sha256="c" * 64,
        tokenizer_provenance={"tokenizer_sha256": "c" * 64},
    ) is None
