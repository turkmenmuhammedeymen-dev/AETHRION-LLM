#!/usr/bin/env bash
# Install AETHRION dependencies with CPU-only PyTorch on CPU runners.
set -Eeuo pipefail

MODE="${1:-full}"
if [[ "$MODE" != "preflight" && "$MODE" != "full" ]]; then
  echo "Usage: bash scripts/install_cpu_training_deps.sh [preflight|full]" >&2
  exit 2
fi

python -m pip install --upgrade pip
python -m pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2"
python -m pip install -e . --no-deps
python -m pip install "numpy>=1.24"

if [[ "$MODE" == "preflight" ]]; then
  python -m pip install "datasets>=3.0"
else
  python -m pip install \
    "fastapi>=0.115.2,<1.0" \
    "starlette>=1.0.1,<2.0" \
    "cryptography>=42,<46" \
    "httpx>=0.27" \
    "uvicorn[standard]>=0.27" \
    "pypdf>=5.0" \
    "python-multipart>=0.0.9" \
    "Pillow>=10" \
    "python-docx>=1.1" \
    "lxml>=5.0,<6.2" \
    "reportlab>=4.0" \
    "gradio[oauth]==5.49.1" \
    "spaces==0.52.1" \
    "huggingface-hub>=0.30,<1.0" \
    "datasets>=3.0" \
    pytest
fi

python -m pip check
python - <<'PY'
import torch
print("PyTorch:", torch.__version__)
print("CUDA build:", torch.version.cuda)
if torch.version.cuda is not None:
    raise SystemExit("Expected a CPU-only PyTorch build on this runner.")
print("CPU_ONLY_TORCH_OK")
PY
