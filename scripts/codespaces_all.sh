#!/usr/bin/env bash
# One-shot Codespaces runner: install, test, audit, resume-train every model, evaluate. Never releases.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
LOG_DIR="codespaces-run-$(date +%Y%m%d-%H%M%S)"; mkdir -p "$LOG_DIR"
step() { echo; echo "=== $* ==="; }
fail=0

step "1/7 Güncel main"
git fetch origin main && git checkout main && git pull --ff-only origin main || fail=1

step "2/7 Bağımlılıklar"
python -m pip install --upgrade pip
python -m pip install -e ".[api,visual,documents,space,data]" pytest "huggingface-hub>=0.30,<1.0" || exit 1

step "3/7 Testler"
python -m pytest -q 2>&1 | tee "$LOG_DIR/pytest.log" | tail -5
[ "${PIPESTATUS[0]}" -eq 0 ] || { echo "TESTLER BAŞARISIZ"; fail=1; }

step "4/7 Model ailesi denetimi (11 model)"
python ci/run_model_family_audit.py --output "$LOG_DIR/family-audit.json" > "$LOG_DIR/family-audit.log" 2>&1 || fail=1
python - "$LOG_DIR/family-audit.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for m in d["models"]:
    print(f"{m['model_id']:9} hazır={m['training_ready']} engel={m.get('training_block_reason')}")
PY

step "4b CHAT/BASE aday derlemi (insan incelemesi için; onay vermez)"
python scripts/prepare_base_candidate.py > "$LOG_DIR/base-candidate.log" 2>&1 \
  && python scripts/prepare_base_chat_candidate.py >> "$LOG_DIR/base-candidate.log" 2>&1 \
  && echo "İnceleme dosyaları: data/processed/base_candidate/ (records.jsonl, manifest.json)" \
  || { echo "BASE aday hazırlığı başarısız (log: $LOG_DIR/base-candidate.log)"; fail=1; }

if [ -z "${HF_TOKEN:-}" ]; then
  echo; echo "HF_TOKEN yok: Codespaces secret olarak ekleyin (Settings > Codespaces > Secrets), sonra bu betiği tekrar çalıştırın."
  exit 1
fi

MODELS="code research safety vision image asr tts vocoder 3d document"
[ -n "${AETHRION_BASE_AUDIT_HMAC_KEY:-}" ] && MODELS="$MODELS chat" || echo "AETHRION_BASE_AUDIT_HMAC_KEY yok: CHAT/BASE eğitimi atlanıyor."

step "5/7 Devam ettirilebilir CPU eğitimi (tamamlananlar hemen atlanır)"
python -u ci/train_on_runner.py --steps 250 --max-rounds 60 --session-timeout 1500 \
  --deadline-minutes "${AETHRION_DEADLINE_MINUTES:-600}" --fresh-on-stale \
  --report "$LOG_DIR/training-summary.json" --models $MODELS 2>&1 | tee "$LOG_DIR/training.log" | grep -E "^\[|SUMMARY" || true
[ "${PIPESTATUS[0]}" -eq 0 ] || { echo "EĞİTİMDE TAMAMLANMAYAN MODEL VAR (log: $LOG_DIR/training.log)"; fail=1; }

step "6/7 Bağımsız değerlendirme (salt okunur)"
python ci/audit_and_evaluate.py --output "$LOG_DIR/evaluation.json" 2>&1 | tee "$LOG_DIR/evaluation.log" | grep -E "^\[" || fail=1

step "7/7 Sonuç"
echo "Raporlar: $LOG_DIR/"
if [ "$fail" -eq 0 ]; then echo "TÜM ADIMLAR BAŞARILI (yayın kararı ayrıca insan onayı ister)."; else echo "BAZI ADIMLAR BAŞARISIZ: yukarıdaki logları inceleyin."; fi
exit "$fail"
