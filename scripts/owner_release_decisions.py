"""Interactive owner release decisions (run by the owner in a terminal). Writes release/decisions.json.

Shows the measured held-out metrics from an evaluation report and asks, per releasable model, whether to
release it and with which thresholds. Nothing is decided automatically.
Usage: python scripts/owner_release_decisions.py --evaluation codespaces-run-*/evaluation.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SUGGESTED = {
    "safety": {"false_negative_rate": 0.10, "calibration_ece": 0.10},
    "asr": {"wer": 0.50, "cer": 0.30},
    "3d": {"chamfer_distance": 0.20, "point_cloud_validity": 0.95},
    "vision": {"recall_at_1": 0.80, "image_text_alignment": 0.10},
}


def ask(prompt: str, default: str) -> str:
    answer = input(f"{prompt} [{default}]: ").strip()
    return answer or default


def main() -> int:
    from ci.release_models import MEASURED
    ap = argparse.ArgumentParser()
    ap.add_argument("--evaluation", required=True)
    ap.add_argument("--output", default="release/decisions.json")
    a = ap.parse_args()
    report = json.loads(Path(a.evaluation).read_text(encoding="utf-8"))
    by_model = {entry["model"]: entry.get("evaluation") or {} for entry in report.get("models", [])}
    owner = ask("Proje sahibi adı (kayda yazılır)", "")
    if not owner:
        print("Ad gerekli; hiçbir karar yazılmadı.")
        return 1
    decisions = {"owner": owner, "models": {}}
    for model in MEASURED:
        metrics = by_model.get(model, {}).get("task_metrics") or {}
        print(f"\n== {model.upper()} ölçümler: " + ", ".join(f"{k}={metrics.get(v)}" for k, v in MEASURED[model].items()))
        if ask("Yayınlansın mı? (e/h)", "h").lower() != "e":
            decisions["models"][model] = {"karar": "hayir"}
            continue
        thresholds = {name: float(ask(f"  {name} eşiği", str(value))) for name, value in SUGGESTED[model].items()}
        decisions["models"][model] = {"karar": "yayin", "esikler": thresholds}
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nKararlar yazıldı: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
