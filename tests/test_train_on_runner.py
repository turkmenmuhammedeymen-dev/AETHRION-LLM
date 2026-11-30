import pytest

from ci.train_on_runner import _has_verified_progress


@pytest.mark.parametrize(
    "progress, expected",
    [
        ({"status": "training_interrupted_not_released", "step": 12}, True),
        ({"status": "training_complete_not_released", "step": 250}, True),
        ({"status": "unknown", "step": None}, False),
        ({"status": "unknown", "step": 12}, False),
        ({"status": "training_interrupted_not_released", "step": None}, False),
        ({"status": "training_interrupted_not_released", "step": True}, False),
        (None, False),
    ],
)
def test_runner_requires_durable_verified_progress(progress, expected):
    assert _has_verified_progress(progress) is expected


def test_training_summary_requires_every_model_to_be_complete():
    from ci.train_on_runner import summarize_training

    summary = {
        "code": {"ok": True, "complete": True, "step": 2500},
        "vision": {"ok": True, "complete": False, "step": 500},
    }
    report, success = summarize_training(summary, ["code", "vision"])
    assert success is False
    assert report["overall_status"] == "training_incomplete_not_released"
    assert report["completed_count"] == 1
    assert report["incomplete_count"] == 1
    assert report["failed_count"] == 0
    assert report["released_count"] == 0


def test_training_summary_rejects_missing_or_failed_models():
    from ci.train_on_runner import summarize_training

    report, success = summarize_training(
        {"code": {"ok": False, "complete": False}},
        ["code", "research"],
    )
    assert success is False
    assert report["overall_status"] == "training_failed_not_released"
    assert report["failed_count"] == 2


def test_training_summary_passes_only_when_all_selected_models_complete():
    from ci.train_on_runner import summarize_training

    report, success = summarize_training(
        {
            "code": {"ok": True, "complete": True, "step": 2500},
            "research": {"ok": True, "complete": True, "step": 1200},
        },
        ["code", "research"],
    )
    assert success is True
    assert report["overall_status"] == "all_models_completed_not_released"
    assert report["completed_count"] == 2
    assert report["released_count"] == 0


def test_cpu_training_workflow_restarts_stale_checkpoints():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / ".github/workflows/train-specialists-cpu.yml").read_text()
    assert "--fresh-on-stale" in text
