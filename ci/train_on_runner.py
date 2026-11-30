"""Resumable training on the CI runner itself (CPU) -- no ZeroGPU quota needed.

Uses the same gated path as the Space: artifact pull -> data-gate preflight/train_family -> verified
checkpoint -> push to the private artifact repo. Sessions pause cleanly and resume. Completion is NOT a
release. Env: HF_TOKEN (required); AETHRION_BASE_AUDIT_HMAC_KEY (needed only for chat)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS = ["code", "research", "safety", "vision", "image", "asr", "tts", "vocoder", "3d", "document", "chat"]


def _has_verified_progress(progress: dict) -> bool:
    return bool(
        isinstance(progress, dict)
        and isinstance(progress.get("step"), int)
        and not isinstance(progress.get("step"), bool)
        and progress.get("step") >= 0
        and progress.get("status") in {
            "training_interrupted_not_released",
            "training_complete_not_released",
        }
    )


def summarize_training(summary: dict, selected_models: list[str]) -> tuple[dict, bool]:
    """A workflow is successful only when every selected model has a verified completion report."""
    complete_count = sum(
        isinstance(summary.get(model), dict)
        and summary[model].get("ok") is True
        and summary[model].get("complete") is True
        for model in selected_models
    )
    failed_count = sum(
        not isinstance(summary.get(model), dict) or summary[model].get("ok") is not True
        for model in selected_models
    )
    incomplete_count = len(selected_models) - complete_count - failed_count
    success = len(summary) == len(selected_models) and complete_count == len(selected_models)
    report = {
        "format": "aethrion-specialist-training-summary-v2",
        "selected_model_count": len(selected_models),
        "completed_count": complete_count,
        "incomplete_count": incomplete_count,
        "failed_count": failed_count,
        "overall_status": "all_models_completed_not_released" if success else (
            "training_failed_not_released" if failed_count else "training_incomplete_not_released"
        ),
        "released_count": 0,
        "models": summary,
    }
    return report, success


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=MODELS)
    ap.add_argument("--steps", type=int, default=250)
    ap.add_argument("--max-rounds", type=int, default=60)
    ap.add_argument("--session-timeout", type=int, default=1500)
    ap.add_argument("--deadline-minutes", type=int, default=330)
    ap.add_argument("--report", default=None, help="Optional JSON summary report path.")
    ap.add_argument("--fresh", action="store_true", help="delete the model's old remote checkpoints first (dataset changed)")
    ap.add_argument("--fresh-on-stale", action="store_true",
                    help="restart from scratch only when the stored checkpoint is incompatible with the approved data/config")
    a = ap.parse_args()
    import time
    t0 = time.time()
    from huggingface_hub import HfApi
    from aethrion.space_session import graceful_runner, run_session
    token = os.environ.get("HF_TOKEN")
    if not token:
        print("HF_TOKEN missing", file=sys.stderr); return 2
    api = HfApi(token=token)
    os.environ.setdefault("AETHRION_ARTIFACT_REPO", f"{api.whoami()['name']}/aethrion-artifacts")
    summary = {}
    for model in a.models:
        if a.fresh:
            try:
                api.delete_folder(path_in_repo=model, repo_id=os.environ["AETHRION_ARTIFACT_REPO"], repo_type="model",
                                  commit_message=f"fresh retrain: remove stale {model} checkpoints")
                print(f"[{model}] fresh: old remote checkpoints removed", flush=True)
            except Exception as exc:
                print(f"[{model}] fresh: nothing removed ({str(exc)[:120]})", flush=True)
        state = {"ok": False, "complete": False, "step": None, "rounds": 0}
        failures = 0
        waits = 0
        for _ in range(a.max_rounds + 8):
            if time.time() - t0 > a.deadline_minutes * 60:
                print(f"[{model}] stopping: job deadline reached (resume by running again)", flush=True); break
            if state["rounds"] >= a.max_rounds: break
            state["rounds"] += 1
            try:
                res = run_session(model, a.steps, root=ROOT, api=api, prepare_chat=True, timeout=a.session_timeout,
                                  runner=graceful_runner, fresh_on_stale=a.fresh_on_stale)
            except Exception as exc:
                if "429" in str(exc) and waits < 8:  # Hub commit rate limit: wait, then retry the same round
                    waits += 1; state["rounds"] -= 1
                    print(f"[{model}] Hub rate limit (429); waiting 10 min (wait {waits}/8)", flush=True)
                    time.sleep(600); continue
                print(f"[{model}] session error: {type(exc).__name__}: {str(exc)[:300]}", flush=True)
                failures += 1
                if failures >= 2: break
                continue
            prog = res.get("progress") or {}
            if res.get("stale_checkpoint_replaced"):
                print(f"[{model}] stale checkpoint quarantined; fresh training started: {res['stale_checkpoint_replaced']}", flush=True)
            print(f"[{model}] round {state['rounds']} trainer_ok={res.get('trainer_ok')} progress={prog} "
                  f"pulled={len(res.get('pulled', []))} pushed={len(res.get('pushed', []))}", flush=True)
            valid_progress = _has_verified_progress(prog)
            if not res.get("trainer_ok") or not valid_progress:
                print(f"[{model}] refusing unverified session: trainer_ok={res.get('trainer_ok')} progress={prog}", flush=True)
                print(f"[{model}] trainer tail: {str(res.get('trainer_tail'))[-12000:]}", flush=True)
                failures += 1
                # Unknown progress is a hard stop: repeating it only re-uploads the same artifact.
                break
            failures = 0
            state.update(ok=True, step=prog.get("step"), complete=bool(prog.get("complete")))
            if state["complete"]: break
        summary[model] = state
    report, all_complete = summarize_training(summary, list(a.models))
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print("SUMMARY", rendered, flush=True)
    if a.report:
        report_path = Path(a.report).resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(str(report_path) + ".tmp")
        temporary.write_text(rendered + "\n", encoding="utf-8")
        temporary.replace(report_path)
    if not all_complete:
        print(
            "TRAINING INCOMPLETE: every selected model must have a verified "
            "training_complete_not_released report.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
