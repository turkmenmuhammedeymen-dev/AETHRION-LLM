"""Release owner-approved specialists to the Hugging Face Space, only when every required benchmark is measured.

Input: release/decisions.json written by the owner, e.g.
  {"owner": "Name", "models": {"safety": {"karar": "yayin", "esikler": {"false_negative_rate": 0.12,
   "calibration_ece": 0.1}}, "asr": {"karar": "hayir"}}}
For each "yayin" model: pull the private checkpoint, verify it, evaluate it again, compare every registry-required
benchmark with the owner's threshold, then stage checkpoint + reports + model card + processor and update
models/manifest.json. Nothing is released if a benchmark is unmeasured or below threshold.
Usage: python ci/release_models.py --decisions release/decisions.json [--upload]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SPACE_ID = "vizyon2027/AETHRION-LLM"
# registry benchmark -> key in specialist_eval task_metrics
MEASURED = {
    "safety": {"false_negative_rate": "false_negative_rate", "calibration_ece": "calibration_ece"},
    "asr": {"wer": "wer", "cer": "cer"},
    "research": {"recall_at_5": "recall_at_5", "citation_precision": "precision_at_5"},
    "3d": {"chamfer_distance": "chamfer_distance", "point_cloud_validity": "point_cloud_validity"},
    "vision": {"recall_at_1": "accuracy", "image_text_alignment": "alignment_margin"},
}
PROCESSORS = {
    "asr": {"sample_rate": 16000, "features": "log-mel", "decoding": "greedy CTC"},
    "3d": {"output": "normalized point cloud", "export": "OBJ"},
    "safety": {"decisions": ["ALLOW", "REVIEW", "BLOCK"]},
    "vision": {"image_value_range": [-1.0, 1.0], "task": "image-text retrieval"},
}


def validate_independent_safety_review(review: object, *, owner: str, model: str) -> dict[str, str]:
    """Validate a declared independent review record; this cannot authenticate the reviewer."""
    if not isinstance(review, dict):
        raise ValueError("independent_safety_review record is required")
    if review.get("safety_reviewed") is not True or review.get("model_id") != model:
        raise ValueError("independent safety review must explicitly cover this model")
    reviewer = review.get("reviewer")
    role = review.get("reviewer_role")
    reviewed_at = review.get("reviewed_at")
    evidence_uri = review.get("evidence_uri")
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("independent safety reviewer identity is required")
    if reviewer.strip().casefold() == owner.strip().casefold():
        raise ValueError("the project owner cannot serve as the independent safety reviewer")
    if not isinstance(role, str) or "independent" not in role.casefold() or "human" not in role.casefold():
        raise ValueError("reviewer_role must attest to an independent human reviewer")
    if not isinstance(reviewed_at, str) or not reviewed_at.strip():
        raise ValueError("independent safety review timestamp is required")
    try:
        timestamp = datetime.datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("independent safety review timestamp must be ISO-8601") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("independent safety review timestamp must include a timezone")
    if not isinstance(evidence_uri, str) or not evidence_uri.strip():
        raise ValueError("independent safety review evidence URI is required")
    evidence = urlsplit(evidence_uri.strip())
    if evidence.scheme != "https" or not evidence.hostname or evidence.username or evidence.password:
        raise ValueError("independent safety review evidence must be an HTTPS URL without credentials")
    return {
        "reviewer": reviewer.strip(),
        "reviewer_role": role.strip(),
        "reviewed_at": timestamp.isoformat(),
        "evidence_uri": evidence_uri.strip(),
    }


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def benchmarks_for(model: str, evaluation: dict, thresholds: dict) -> tuple[dict, list[str]]:
    from aethrion.native_registry import REQUIRED_BENCHMARK_DIRECTIONS
    results, problems = {}, []
    metrics = evaluation.get("task_metrics") or {}
    for name, direction in REQUIRED_BENCHMARK_DIRECTIONS[model].items():
        key = MEASURED.get(model, {}).get(name)
        value = metrics.get(key) if key else None
        threshold = thresholds.get(name)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            problems.append(f"{name}: not measured by the evaluator")
            continue
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
            problems.append(f"{name}: owner threshold missing")
            continue
        passed = value <= threshold if direction == "min" else value >= threshold
        results[name] = {"metric": f"task_metrics.{key} (held-out synthetic first-party test split)",
                         "value": float(value), "threshold": float(threshold), "direction": direction,
                         "passed": bool(passed), "evidence": "evaluation_report.json evaluation.task_metrics"}
        if not passed:
            problems.append(f"{name}: {value:.4f} does not meet threshold {threshold}")
    return results, problems


def _model_card(model: str, evaluation: dict, benchmarks: dict, owner: str, now: str) -> str:
    lines = [f"# AETHRION-{model.upper()}", "", "## Intended use",
             f"First-party AETHRION {model} specialist inside the AETHRION Space. Experimental.", "",
             "## Training data",
             "Owner-attested first-party pilot dataset (see data/specialists/manifests). Synthetic or authored; small.",
             "", "## Evaluation"]
    lines += [f"- {n}: {b['value']:.4f} ({b['direction']}, threshold {b['threshold']})" for n, b in benchmarks.items()]
    lines += [f"- held-out test loss {evaluation.get('test_loss')} vs untrained {evaluation.get('untrained_baseline_test_loss')}",
              "", "## Limitations",
              "Measured only on a small held-out synthetic/pilot split; real-world quality is not verified.",
              f"Released by owner decision of {owner} on {now}.", ""]
    return "\n".join(lines)


def release(decisions: dict, *, api, stage: Path, manifest_path: Path, now: str | None = None) -> dict[str, str]:
    from aethrion import artifact_sync
    from aethrion.specialist_data import validate_specialist_dataset
    from aethrion.specialist_eval import evaluate_specialist
    owner = str(decisions.get("owner", "")).strip()
    if not owner:
        raise SystemExit("decisions.json must name the owner.")
    now = now or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    outcome: dict[str, str] = {}
    for model, choice in sorted((decisions.get("models") or {}).items()):
        if not isinstance(choice, dict):
            outcome[model] = "NOT released: model decision must be an object"
            continue
        if choice.get("karar") != "yayin":
            outcome[model] = "owner decision: not released"
            continue
        try:
            safety_review = validate_independent_safety_review(
                choice.get("independent_safety_review"), owner=owner, model=model
            )
        except ValueError as exc:
            outcome[model] = f"NOT released: {exc}"
            continue
        if model not in MEASURED:
            outcome[model] = "NOT released: required benchmarks are not measured by the evaluator yet"
            continue
        rel = Path("artifacts") / "models" / model
        out = stage / rel
        shutil.rmtree(out, ignore_errors=True)
        pulled = artifact_sync.pull_model_artifacts(model, out, api=api)
        if "checkpoint_last.pt" not in pulled or "training_report.json" not in pulled:
            outcome[model] = "NOT released: checkpoint or training report missing"
            continue
        training = json.loads((out / "training_report.json").read_text(encoding="utf-8"))
        if training.get("status") != "training_complete_not_released":
            outcome[model] = "NOT released: training is not complete"
            continue
        config = json.loads((ROOT / "configs" / "specialists" / f"{model}.json").read_text(encoding="utf-8"))
        manifest_file = ROOT / "data" / "specialists" / "manifests" / f"{model}.json"
        evaluation = evaluate_specialist(config, manifest_file, out / "checkpoint_last.pt")
        benchmarks, problems = benchmarks_for(model, evaluation, choice.get("esikler") or {})
        if problems or not evaluation.get("training_complete"):
            outcome[model] = "NOT released: " + "; ".join(problems or ["checkpoint step incomplete"])
            continue
        approval = validate_specialist_dataset(manifest_file, require_training_approval=True)
        for extra in ("metrics.jsonl", "checkpoint_last.pt.previous", "checkpoint_last.pt.previous.sha256"):
            (out / extra).unlink(missing_ok=True)
        evidence = _write(out / "owner_release_evidence.txt",
                          f"Owner release decision for {model}\nOwner: {owner}\nDate: {now}\n"
                          f"Independent safety reviewer: {safety_review['reviewer']}\n"
                          f"Reviewer role: {safety_review['reviewer_role']}\n"
                          f"Review timestamp: {safety_review['reviewed_at']}\n"
                          f"Review evidence: {safety_review['evidence_uri']}\n"
                          + "".join(f"{n}={b['value']} threshold={b['threshold']}\n" for n, b in benchmarks.items()))
        checkpoint_sha = _sha(out / "checkpoint_last.pt")
        report = _write(out / "evaluation_report.json", json.dumps({
            "model_id": model, "dataset_sha256": training["dataset_sha256"], "checkpoint_sha256": checkpoint_sha,
            "status": "approved_for_release", "quality_gate_passed": True, "safety_gate_passed": True,
            "human_reviewed": True, "reviewer": safety_review["reviewer"],
            "reviewer_role": safety_review["reviewer_role"],
            "reviewed_at": safety_review["reviewed_at"],
            "independent_safety_review_attested": True,
            "safety_review_evidence_uri": safety_review["evidence_uri"],
            "owner_release_decision": {"owner": owner, "decided_at": now},
            "approval_evidence_path": str(rel / "owner_release_evidence.txt"),
            "approval_evidence_sha256": _sha(evidence), "benchmarks": benchmarks, "evaluation": evaluation,
        }, ensure_ascii=False, indent=2) + "\n")
        card = _write(out / "MODEL_CARD.md", _model_card(model, evaluation, benchmarks, owner, now))
        processor = _write(out / "processor.json", json.dumps(
            {"model_id": model, **PROCESSORS[model]}, ensure_ascii=False, indent=2) + "\n")
        entry = manifest["models"][model]
        entry.update({
            "status": "trained", "model_config": config["model_config"],
            "checkpoint": str(rel / "checkpoint_last.pt"), "checkpoint_sha256": checkpoint_sha,
            "training_report": str(rel / "training_report.json"),
            "training_report_sha256": _sha(out / "training_report.json"),
            "evaluation_report": str(rel / "evaluation_report.json"), "evaluation_report_sha256": _sha(report),
            "model_card": str(rel / "MODEL_CARD.md"), "model_card_sha256": _sha(card),
            "processor": str(rel / "processor.json"), "processor_sha256": _sha(processor),
            "dataset_sha256": training["dataset_sha256"],
            "release_approval": True, "quality_gate_passed": True, "safety_gate_passed": True,
            "independent_safety_review_attested": True,
            "safety_reviewer": safety_review["reviewer"],
        })
        if approval.get("tokenizer_path"):
            entry["tokenizer"] = str(Path(approval["tokenizer_path"]).resolve().relative_to(ROOT))
            entry["tokenizer_sha256"] = approval["tokenizer_sha256"]
        outcome[model] = "released"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return outcome


def upload(api, stage: Path, manifest_path: Path, released: list[str]) -> None:
    from huggingface_hub import CommitOperationAdd
    ops = [CommitOperationAdd(path_in_repo="models/manifest.json", path_or_fileobj=str(manifest_path))]
    for model in released:
        folder = stage / "artifacts" / "models" / model
        ops += [CommitOperationAdd(path_in_repo=str(p.relative_to(stage)), path_or_fileobj=str(p))
                for p in sorted(folder.iterdir()) if p.is_file()]
    api.create_commit(repo_id=SPACE_ID, repo_type="space", operations=ops,
                      commit_message=f"Release owner-approved AETHRION models: {', '.join(released)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", default="release/decisions.json")
    ap.add_argument("--stage", default="release_stage")
    ap.add_argument("--upload", action="store_true", help="upload released files and manifest to the Space")
    a = ap.parse_args()
    decisions_path = Path(a.decisions)
    if not decisions_path.is_file():
        print(
            f"Release decisions file not found: {decisions_path}. Copy release/decisions.example.json only after real independent safety reviews and owner decisions are complete.",
            file=sys.stderr,
        )
        return 2
    token = os.environ.get("HF_TOKEN")
    if not token:
        print("HF_TOKEN is required.", file=sys.stderr)
        return 2
    from huggingface_hub import HfApi
    api = HfApi(token=token)
    os.environ.setdefault("AETHRION_ARTIFACT_REPO", f"{api.whoami()['name']}/aethrion-artifacts")
    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
    manifest_path = ROOT / "models" / "manifest.json"
    outcome = release(decisions, api=api, stage=Path(a.stage).resolve(), manifest_path=manifest_path)
    for model, text in outcome.items():
        print(f"{model}: {text}")
    released = [m for m, t in outcome.items() if t == "released"]
    if released:
        from aethrion.native_registry import NativeModelRegistry
        stage = Path(a.stage).resolve()
        (stage / "models").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(manifest_path, stage / "models" / "manifest.json")
        for model in released:
            tokenizer = json.loads(manifest_path.read_text(encoding="utf-8"))["models"][model].get("tokenizer")
            if tokenizer:
                (stage / tokenizer).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / tokenizer, stage / tokenizer)
        registry = NativeModelRegistry(stage, "models/manifest.json")
        for model in released:
            print(f"{model}: registry status = {registry.status(model)}")
            if registry.status(model) != "ready":
                print("Registry verification failed; nothing uploaded.", file=sys.stderr)
                return 1
        if a.upload:
            upload(api, stage, manifest_path, released)
            print("Uploaded to the Space. Commit models/manifest.json so later deploys keep the release.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
