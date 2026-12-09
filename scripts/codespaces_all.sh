#!/usr/bin/env bash
# Safe one-shot Codespaces runner: CPU-only install, tests, audits, resumable training and evaluation.
# It NEVER publishes models, commits, pushes, or changes release decisions.
set -Eeuo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

step() { echo; echo "=== $* ==="; }
fail=0
tests_ok=0
specialist_preflight_ok=0

step "1/8 Repository safety and synchronization"
branch="$(git branch --show-current)"
if [[ "$branch" != "main" ]]; then
  echo "Run this from a clean main branch (current: $branch). No branch was changed."
  exit 2
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "Working tree is not clean. Commit or stash your work before running this script."
  exit 2
fi
git fetch origin main
git pull --ff-only origin main

LOG_DIR="codespaces-run-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$LOG_DIR"

step "2/8 CPU-only dependencies"
bash scripts/install_cpu_training_deps.sh full

step "3/8 Full test suite"
set +e
python -m pytest -q 2>&1 | tee "$LOG_DIR/pytest.log"
rc=${PIPESTATUS[0]}
set -e
if (( rc != 0 )); then
  echo "TEST SUITE FAILED (exit $rc)"
  fail=1
else
  echo "TEST SUITE PASSED"
  tests_ok=1
fi

step "4/8 Read-only diagnostics, model audit and BASE/CHAT candidate preparation"
python scripts/codespaces_preflight.py 2>&1 | tee "$LOG_DIR/codespaces-preflight.log"
if ! python ci/run_model_family_audit.py --output "$LOG_DIR/family-audit.json" > "$LOG_DIR/family-audit.log" 2>&1; then
  cat "$LOG_DIR/family-audit.log"
  fail=1
else
  python - "$LOG_DIR/family-audit.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
for model in data.get("models", []):
    print(f"{model['model_id']:9} ready={model.get('training_ready')} blocker={model.get('training_block_reason')}")
PY
fi

if python scripts/prepare_base_candidate.py --output-dir "$LOG_DIR/base_candidate" > "$LOG_DIR/base-candidate.log" 2>&1; then
  cat "$LOG_DIR/base-candidate.log"
  if python scripts/prepare_base_chat_candidate.py --base-dir "$LOG_DIR/base_candidate" > "$LOG_DIR/chat-candidate.log" 2>&1; then
    cat "$LOG_DIR/chat-candidate.log"
  else
    cat "$LOG_DIR/chat-candidate.log"
    echo "CHAT candidate preparation needs owner review."
    fail=1
  fi
else
  cat "$LOG_DIR/base-candidate.log"
  echo "BASE candidate preparation did not complete."
  fail=1
fi

step "5/8 Atomic specialist training preflight"
SPECIALISTS="code research safety vision image asr tts vocoder 3d document"
set +e
python ci/trigger_space_training.py --preflight-only --models $SPECIALISTS 2>&1 | tee "$LOG_DIR/training-preflight.log"
preflight_rc=${PIPESTATUS[0]}
set -e
if (( preflight_rc == 0 )) && grep -q "^PRE-FLIGHT PASSED:" "$LOG_DIR/training-preflight.log"; then
  specialist_preflight_ok=1
  echo "All ten specialist approval and artifact-hash gates passed."
else
  echo "Specialist preflight did not pass. No specialist training will start."
  fail=1
fi

step "6/8 Resumable CPU training (no release)"
if (( tests_ok != 1 )); then
  echo "Tests did not pass; training is blocked."
  fail=1
elif (( specialist_preflight_ok != 1 )); then
  echo "Family preflight did not pass; training is blocked."
  fail=1
elif [[ -z "${HF_TOKEN:-}" ]]; then
  echo "HF_TOKEN is missing. Add it as a Codespaces secret to enable private artifact access."
  echo "Training was not started."
  fail=1
else
  MODELS="$SPECIALISTS"
  if [[ -n "${AETHRION_BASE_AUDIT_HMAC_KEY:-}" ]]; then
    MODELS="$MODELS chat"
  else
    echo "AETHRION_BASE_AUDIT_HMAC_KEY is missing: CHAT/BASE training is intentionally omitted."
    fail=1
  fi

  set +e
  python -u ci/train_on_runner.py \
    --steps 250 \
    --max-rounds 60 \
    --session-timeout 1500 \
    --deadline-minutes "${AETHRION_DEADLINE_MINUTES:-600}" \
    --fresh-on-stale \
    --report "$LOG_DIR/training-summary.json" \
    --models $MODELS 2>&1 | tee "$LOG_DIR/training.log"
  rc=${PIPESTATUS[0]}
  set -e
  if (( rc != 0 )); then
    echo "Training is incomplete or failed (exit $rc); see $LOG_DIR/training.log"
    fail=1
  fi
fi

step "7/8 Independent read-only evaluation"
set +e
python ci/audit_and_evaluate.py --output "$LOG_DIR/evaluation.json" 2>&1 | tee "$LOG_DIR/evaluation.log"
rc=${PIPESTATUS[0]}
set -e
if (( rc != 0 )); then
  echo "Evaluation failed (exit $rc)."
  fail=1
fi

step "8/8 Release safety boundary"
echo "No model was released."
echo "No manifest was promoted, no release decision was made, and no commit or push was performed."
echo "A human must review held-out metrics, safety results, provenance and model-specific evidence."
echo "If a model later qualifies, use the separate owner release-decision workflow deliberately."

step "9/9 Final status"
echo "Reports: $LOG_DIR/"
if (( fail == 0 )); then
  echo "ALL REQUESTED AUTOMATED CHECKS COMPLETED. This does not mean models are release-ready."
else
  echo "INCOMPLETE: inspect the logs above. Missing secrets, failed tests, blocked data gates or unfinished training must be resolved."
fi
exit "$fail"
