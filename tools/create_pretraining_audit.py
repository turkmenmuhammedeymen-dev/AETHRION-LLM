"""Generate a machine-readable, non-executing training preflight audit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from aethrion.train_family import MODEL_IDS, run_family


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = run_family(args.root, selected=list(MODEL_IDS), execute=False)
    report.update({
        "format": "aethrion-pretraining-audit-v1",
        "audit_only": True,
        "training_started": False,
        "human_dataset_approval_completed": False,
        "human_safety_review_completed": False,
        "release_approval": False,
    })
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    temporary.replace(target)
    print(json.dumps({"output": str(target), "model_count": report["model_count"],
                      "ready_count": report["ready_count"], "blocked_count": report["blocked_count"]}))
    return 0 if report["blocked_count"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
