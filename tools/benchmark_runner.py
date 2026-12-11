"""Common, task-neutral benchmark report builder for all AETHRION model families.

This tool evaluates supplied prediction records; it does not load models or claim
that synthetic fixtures are independent quality evidence.
Input JSONL rows: {"model_id":"chat","task":"...","expected":"...","actual":"...","latency_ms":12}
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

MODEL_IDS = ("chat", "code", "vision", "image", "asr", "tts", "3d",
             "research", "document", "safety", "vocoder")


def build_report(input_path: str | Path, require_all_models: bool = True) -> dict[str, Any]:
    source = Path(input_path)
    rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    errors: list[dict[str, Any]] = []
    with source.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append({"line": line_number, "error": f"invalid_json: {exc.msg}"})
                continue
            if not isinstance(row, dict):
                errors.append({"line": line_number, "error": "row_must_be_object"})
                continue
            model_id, task = row.get("model_id"), row.get("task")
            if model_id not in MODEL_IDS or not isinstance(task, str) or not task.strip():
                errors.append({"line": line_number, "error": "invalid_model_id_or_task"})
                continue
            if "expected" not in row or "actual" not in row:
                errors.append({"line": line_number, "error": "expected_and_actual_required"})
                continue
            latency = row.get("latency_ms")
            if latency is not None and (
                isinstance(latency, bool) or not isinstance(latency, (int, float))
                or not math.isfinite(latency) or latency < 0
            ):
                errors.append({"line": line_number, "error": "latency_ms_must_be_nonnegative_finite"})
                continue
            rows[model_id].append(row)

    model_reports = {}
    for model_id in MODEL_IDS:
        samples = rows.get(model_id, [])
        task_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in samples:
            task_groups[row["task"]].append(row)
        comparable = [r for r in samples if isinstance(r["expected"], (str, int, float, bool))
                      and not isinstance(r["expected"], list)]
        matches = sum(r["expected"] == r["actual"] for r in comparable)
        latencies = sorted(r["latency_ms"] for r in samples if r.get("latency_ms") is not None)
        model_reports[model_id] = {
            "sample_count": len(samples),
            "task_count": len(task_groups),
            "exact_match_comparable_count": len(comparable),
            "exact_match_count": matches,
            "exact_match_rate": matches / len(comparable) if comparable else None,
            "latency_ms": {
                "count": len(latencies),
                "mean": sum(latencies) / len(latencies) if latencies else None,
                "p50": latencies[(len(latencies) - 1) // 2] if latencies else None,
                "max": max(latencies) if latencies else None,
            },
            "tasks": {task: len(values) for task, values in sorted(task_groups.items())},
        }
    missing = [model for model in MODEL_IDS if not rows.get(model)]
    return {
        "format": "aethrion-common-benchmark-v1",
        "evaluation_kind": "prediction_record_analysis",
        "independent_evaluation": False,
        "release_approval": False,
        "model_count": len(MODEL_IDS),
        "models": model_reports,
        "missing_models": missing,
        "input_errors": errors,
        "complete_coverage": not missing and not errors,
        "required_all_models": require_all_models,
        "coverage_requirement_met": (not require_all_models or not missing) and not errors,
        "warning": (
            "Exact-match is only a generic diagnostic. It is not a substitute for "
            "task-specific metrics, held-out data, human review, or independent evaluation."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Prediction JSONL produced by a model-specific adapter.")
    parser.add_argument("--output", required=True, help="JSON report path.")
    parser.add_argument("--allow-partial", action="store_true", help="Do not require samples from all eleven models.")
    args = parser.parse_args()
    report = build_report(args.input, require_all_models=not args.allow_partial)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    print(json.dumps({"output": str(target), "complete_coverage": report["complete_coverage"],
                      "missing_models": report["missing_models"], "input_errors": len(report["input_errors"])},
                     ensure_ascii=False))
    return 0 if report["coverage_requirement_met"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
