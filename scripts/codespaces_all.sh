#!/usr/bin/env bash
# One-shot Codespaces runner: install, test, audit, resume-train every model, evaluate. Never releases.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
LOG_DIR="codespaces-run-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$LOG_DIR"
step() { echo; echo "=== $* ==="; }
fail=0

step "1/8 Güncel main"
git fetch origin main && git checkout main && git pull --ff-only origin main || fail=1

step "2/8 Bağımlılıklar"
python -m pip install --upgrade pip
python -m pip install -e ".[api,visual,documents,space,data]" pytest "huggingface-hub>=0.30,<1.0" || exit 1

step "3/8 Testler"
python -m pytest -q 2>&1 | tee "$LOG_DIR/pytest.log" | tail -5
[ "${PIPESTATUS[0]}" -eq 0 ] || { echo "TESTLER BAŞARISIZ"; fail=1; }

step "4/8 Model ailesi denetimi (11 model)"
python ci/run_model_family_audit.py --output "$LOG_DIR/family-audit.json" > "$LOG_DIR/family-audit.log" 2>&1 || fail=1
python - "$LOG_DIR/family-audit.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for m in d["models"]:
    print(f"{m['model_id']:9} hazır={m['training_ready']} engel={m.get('training_block_reason')}")
PY

if [ -z "${HF_TOKEN:-}" ]; then
  echo; echo "HF_TOKEN yok: Codespaces secret olarak ekleyin (Settings > Codespaces > Secrets), sonra bu betiği tekrar çalıştırın."
  exit 1
fi

MODELS="code research safety vision image asr tts vocoder 3d document"
[ -n "${AETHRION_BASE_AUDIT_HMAC_KEY:-}" ] && MODELS="$MODELS chat" || echo "AETHRION_BASE_AUDIT_HMAC_KEY yok: CHAT/BASE eğitimi atlanıyor."

step "5/8 Devam ettirilebilir CPU eğitimi (tamamlananlar hemen atlanır)"
python -u ci/train_on_runner.py --steps 250 --max-rounds 60 --session-timeout 1500 \
  --deadline-minutes "${AETHRION_DEADLINE_MINUTES:-600}" --fresh-on-stale \
  --report "$LOG_DIR/training-summary.json" --models $MODELS 2>&1 | tee "$LOG_DIR/training.log" | grep -E "^\[|SUMMARY" || true
[ "${PIPESTATUS[0]}" -eq 0 ] || { echo "EĞİTİMDE TAMAMLANMAYAN MODEL VAR (log: $LOG_DIR/training.log)"; fail=1; }

step "6/8 Bağımsız değerlendirme (salt okunur)"
python ci/audit_and_evaluate.py --output "$LOG_DIR/evaluation.json" 2>&1 | tee "$LOG_DIR/evaluation.log" | grep -E "^\[" || fail=1

step "7/8 Yayın kararları (yalnızca SEN karar verirsin)"
python scripts/owner_release_decisions.py --evaluation "$LOG_DIR/evaluation.json" \
  && python ci/release_models.py --decisions release/decisions.json --upload 2>&1 | tee "$LOG_DIR/release.log" \
  && git add models/manifest.json release/decisions.json \
  && { git diff --cached --quiet || { git commit -m "Release owner-approved AETHRION models" && git push origin main; }; } \
  || { echo "Yayın adımı tamamlanmadı (log: $LOG_DIR/release.log)"; fail=1; }

step "8/8 Sonuç"
echo "Raporlar: $LOG_DIR/"
if [ "$fail" -eq 0 ]; then echo "TÜM ADIMLAR BAŞARILI (yayın kararı ayrıca insan onayı ister)."; else echo "BAZI ADIMLAR BAŞARISIZ: yukarıdaki logları inceleyin."; fi
exit "$fail"
