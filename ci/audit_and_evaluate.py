"""Read-only audit + held-out evaluation of the specialist checkpoints in the private artifact repo.

Pulls each model's checkpoint into a scratch directory, verifies sha256 sidecars, loads with
weights_only, checks finite weights/step/dataset binding and runs aethrion.specialist_eval.
Writes a JSON report. Never trains, never pushes, never changes a release status.
Exit code is non-zero only when an integrity check fails (missing/corrupt/mismatched checkpoint)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS = ["code", "research", "safety", "vision", "image", "asr", "tts", "vocoder", "3d", "document"]


def validate_training_report_binding(
    model_id: str,
    report: dict,
    checkpoint_sha256: str,
    *,
    progress: dict | None = None,
    tokenizer_sha256: str | None = None,
    tokenizer_provenance: dict | None = None,
) -> None:
    """Reject stale completion reports that no longer describe the current artifact bundle."""
    if not isinstance(report, dict) or report.get("model_id") != model_id:
        raise ValueError("training report model_id does not match the requested model")
    status = report.get("status")
    reported_checkpoint_hash = report.get("checkpoint_sha256")
    if reported_checkpoint_hash is not None and reported_checkpoint_hash != checkpoint_sha256:
        raise ValueError("training report checkpoint SHA-256 does not match the current checkpoint")
    if status in {"training_complete_not_released", "instruction_tuning_complete_not_released"}:
        if reported_checkpoint_hash != checkpoint_sha256:
            raise ValueError("completed training report is missing the current checkpoint SHA-256")
        if progress and progress.get("status") in {"running", "resuming", "interrupted"}:
            raise ValueError("completed training report conflicts with non-completed progress state")
        if model_id == "chat" and progress:
            report_step = report.get("step", report.get("steps"))
            progress_step = progress.get("step")
            if type(report_step) is int and type(progress_step) is int and report_step != progress_step:
                raise ValueError("CHAT training report step does not match the current progress record")
    if tokenizer_provenance is not None:
        provenance_hash = tokenizer_provenance.get("tokenizer_sha256")
        if not isinstance(provenance_hash, str) or len(provenance_hash) != 64:
            raise ValueError("tokenizer provenance is missing a valid tokenizer SHA-256")
        if tokenizer_sha256 is not None and provenance_hash != tokenizer_sha256:
            raise ValueError("tokenizer file does not match its provenance SHA-256")
        report_hash = report.get("tokenizer_sha256")
        if report_hash and report_hash != provenance_hash:
            raise ValueError("training report tokenizer SHA-256 does not match current tokenizer provenance")


def load_verified_artifact_metadata(model_id: str, directory: Path) -> tuple[dict, str]:
    """Verify checkpoint, report, progress and tokenizer provenance as one artifact generation."""
    from aethrion.checkpoint import verify_checkpoint, sha256_file
    report_path = directory / "training_report.json"
    checkpoint_path = directory / "checkpoint_last.pt"
    if not report_path.is_file() or not checkpoint_path.is_file():
        raise ValueError("training report or checkpoint is missing")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    checkpoint_sha256 = verify_checkpoint(checkpoint_path)
    progress_path = directory / "progress.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.is_file() else None
    tokenizer_path = directory / "tokenizer.json"
    provenance_path = directory / "tokenizer.json.provenance.json"
    tokenizer_sha256 = sha256_file(tokenizer_path) if tokenizer_path.is_file() else None
    provenance = (
        json.loads(provenance_path.read_text(encoding="utf-8"))
        if provenance_path.is_file() else None
    )
    validate_training_report_binding(
        model_id, report, checkpoint_sha256, progress=progress,
        tokenizer_sha256=tokenizer_sha256, tokenizer_provenance=provenance,
    )
    return report, checkpoint_sha256


def audit_model(model, scratch, api):
    from aethrion import artifact_sync
    from aethrion.specialist_eval import evaluate_specialist
    cfg_path = ROOT / "configs" / "specialists" / f"{model}.json"
    config = json.loads(cfg_path.read_text(encoding="utf-8"))
    out = Path(scratch) / model
    pulled = artifact_sync.pull_model_artifacts(model, out, api=api)
    entry = {"model": model, "pulled": pulled, "integrity_ok": False}
    if "checkpoint_last.pt" not in pulled or "checkpoint_last.pt.sha256" not in pulled:
        entry["error"] = "checkpoint or sha256 sidecar missing in artifact repo"
        return entry
    manifest = ROOT / "data" / "specialists" / "manifests" / f"{model}.json"
    try:
        report, checkpoint_sha256 = load_verified_artifact_metadata(model, out)
        entry["training_report"] = {k: report.get(k) for k in ("status", "step", "steps", "validation_loss", "held_out_test_loss", "checkpoint_sha256")}
        entry["checkpoint_sha256"] = checkpoint_sha256
        entry["evaluation"] = evaluate_specialist(config, manifest, out / "checkpoint_last.pt")
        entry["integrity_ok"] = True
    except Exception as exc:
        entry["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        entry["trace"] = traceback.format_exc()[-600:]
    return entry


def audit_chat_artifacts(scratch, api):
    """Check BASE/CHAT artifact/report binding without treating it as a release evaluation."""
    from aethrion import artifact_sync
    out = Path(scratch) / "chat"
    pulled = artifact_sync.pull_model_artifacts("chat", out, api=api)
    entry = {"model": "chat", "pulled": pulled, "integrity_ok": False}
    required = {"checkpoint_last.pt", "checkpoint_last.pt.sha256", "training_report.json"}
    if not required.issubset(set(pulled)):
        entry["error"] = "CHAT checkpoint, checksum sidecar or training report is missing"
        return entry
    try:
        report, checkpoint_sha256 = load_verified_artifact_metadata("chat", out)
        entry["training_report"] = {
            key: report.get(key)
            for key in ("status", "step", "steps", "held_out_test_loss", "checkpoint_sha256")
        }
        entry["checkpoint_sha256"] = checkpoint_sha256
        entry["quality_evaluation"] = "not_run_by_artifact_binding_audit"
        entry["integrity_ok"] = True
    except Exception as exc:
        entry["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default="/tmp/aethrion-specialist-evaluation.json")
    ap.add_argument("--models", nargs="+", default=MODELS)
    a = ap.parse_args()
    token = os.environ.get("HF_TOKEN")
    if not token:
        print("HF_TOKEN missing (CircleCI context aethrion-deploy).", file=sys.stderr)
        return 2
    from huggingface_hub import HfApi
    api = HfApi(token=token)
    owner = api.whoami().get("name")
    os.environ.setdefault("AETHRION_ARTIFACT_REPO", f"{owner}/aethrion-artifacts")
    scratch = Path("/tmp/aethrion-audit")
    chat_result = audit_chat_artifacts(scratch, api)
    print(f"[chat] integrity_ok={chat_result['integrity_ok']} report={chat_result.get('training_report')} err={chat_result.get('error')}", flush=True)
    results = [chat_result]
    for m in a.models:
        r = audit_model(m, scratch, api)
        ev = r.get("evaluation", {})
        print(f"[{m}] integrity_ok={r['integrity_ok']} step={ev.get('checkpoint_step')}/{ev.get('max_steps')} "
              f"test_loss={ev.get('test_loss')} baseline={ev.get('untrained_baseline_test_loss')} "
              f"learning={ev.get('evidence_of_learning')} task={ev.get('task_metrics')} gen={ev.get('code_generation')} base_task={ev.get('untrained_baseline_task_metrics')} err={r.get('error')}", flush=True)
        results.append(r)
    report = {"format": "aethrion-specialist-evaluation-v1", "released_models": [], "models": results,
              "note": "Specialist evaluation uses held-out synthetic first-party data; CHAT receives artifact-binding checks only. This is not a release decision."}
    Path(a.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if all(r["integrity_ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
