# AETHRION-LLM

**Intelligence Without Limits.** AETHRION-LLM is a from-scratch model research and engineering project. Its native inference policy is local-only: AETHRION models must be initialized and trained by this project. It does not load third-party pretrained weights or silently fall back to hosted model APIs.

> **Verified status (2026-12-11):** The private artifact repository contains training reports and checkpoints for all eleven model IDs. Ten specialist reports (CODE, VISION, IMAGE, ASR, TTS, 3D, RESEARCH, DOC, SAFE and VOCODER) state `training_complete_not_released`; their checkpoint SHA-256 sidecars match the report values, and their report dataset hashes match the corresponding specialist manifests. These are small CPU pilot runs on small datasets (for example, CODE has 163 records and VISION 360); they are not comparable to a multi-billion-parameter foundation model or evidence of production capability. CHAT is `blocked`: there is no approved `data/specialists/manifests/chat.json`, its progress record says `interrupted`, and its checkpoint sidecar does not match its training report. The checkpoint binaries have not yet been independently downloaded and re-hashed in this audit. No evaluation reports exist and no model is release-ready. The remaining release path requires independent safety review, held-out benchmarks, integrity verification and explicit owner release decisions. Passing software tests or a preflight is not evidence of production capability.

## Model family

The family has **12 members: 11 native model programs plus the AETHRION Mail Agent** (the 12th member). The Mail Agent is an application agent, not a separate set of weights: it runs on the native CHAT model through AETHRION CONNECT, so it inherits CHAT's release gate and has its own safety screening ([runbook](docs/EMAIL_AGENT_RUNBOOK.md)). The audits and release gates below count the 11 trained models.


AETHRION-BASE, CODE, VISION, IMAGE, ASR, TTS, VOCODER, 3D, RESEARCH, DOC and SAFE are separate model programs with independent artifacts and release gates. A feature remains unavailable until its own checkpoint, tokenizer/processor, training report, held-out evaluation, safety review, integrity hashes and human release approval are present.

See [the native-only model-family specification](docs/NATIVE_ONLY_MODEL_FAMILY.md), [the roadmap](docs/ROADMAP.md), and [the product AI integration matrix](docs/PRODUCT_AI_INTEGRATION_MATRIX.md) for architecture, status and integration scope.

## Source of truth and deployment

GitHub is the source of truth for code, branches, reviews, tests and CI configuration. The Hugging Face Space is the deployed application.

The active GitHub Actions workflow `.github/workflows/aethrion.yml` runs tests for pushes and pull requests to `main`; after a successful push test it stages the canonical runtime and deploys to `vizyon2027/AETHRION-LLM`. The same workflow supports explicit manual audit and training actions. Training is a separate operation and must never be confused with deployment or CI success. The repository also retains `.circleci/config.yml`; do not assume CircleCI jobs are active merely because that configuration file exists.

The GitHub Actions repository secrets used by deployment/training are `HF_TOKEN`, `AETHRION_SPACE_USERNAME` and `AETHRION_SPACE_PASSWORD`; BASE corpus preparation additionally requires `AETHRION_BASE_AUDIT_HMAC_KEY`. The Space separately needs its own `HF_TOKEN` secret for private artifact synchronization. Add secrets only in the appropriate provider settings UI; never commit or paste them into source files or chat.

## Data governance and training

AETHRION's current data policy permits only first-party, owner-authored
material. Do not download, prepare, or train on third-party datasets, including
public-domain or openly licensed corpora. For each owner-authored source,
preserve documented authorship, rights-holder role, provenance and SHA-256
hashes. Review privacy and quality; speech data additionally requires explicit
speaker consent for the intended model objective. Automated checks validate
recorded evidence but do not make legal or consent decisions.

Keep raw data, prepared corpora, NPZ datasets, tokenizers, checkpoints and
private evaluation material outside Git unless a separately reviewed release
policy explicitly permits publication. Each specialist manifest is independently
checked for first-party origin, rights, privacy, quality and safety evidence.
The current pilot datasets are not approved for training; see
[the 2026-11-25 dataset governance reconciliation](docs/review/DATASET_RECONCILIATION_2026-11-25.md).
The BASE corpus gate remains closed until its prepared corpus, tokenizer and
provenance report are present. The training gate must remain closed until each
dataset and every required source review has been genuinely approved.

Specialist test fixtures are explicitly marked test-only and are validated in
schema/integrity mode without training approval; production preflight continues
to require the full source-rights and human-approval checks. Automated checks
validate recorded evidence; they do not make legal or consent decisions.

BASE pretraining, instruction tuning and each specialist training stage have separate data and evaluation requirements. Training reports are not releases. Do not represent a smoke test or synthetic fixture as production training data.

## Checkpoints and model artifacts

No model is marked `trained` or released in `models/manifest.json`. Ten entries now distinguish `training_complete_not_released` from `not_trained`; CHAT is `blocked` on an artifact integrity discrepancy. Private artifact-repository files and checkpoint filenames alone do not establish that a checkpoint is valid, complete, evaluated or releasable. The deployed Space intentionally excludes unapproved checkpoints. Do not fabricate placeholder weights or change a model to `trained` until genuine artifacts pass integrity, evaluation and safety gates.

## Development and tests

Python 3.10+ and PyTorch 2.2+ are required for local development. A compatible GPU is needed for practical large-scale training.

Install:
```bash
python -m pip install --upgrade pip
python -m pip install -e ".[api,visual,documents,space,data]"

See [Native Assistant API](docs/ASSISTANT_API.md) for authenticated text routing and its fail-closed behavior.
```

Run tests:
```bash
python -m pytest -q
```

Codespaces is optional and CPU-only in this project. Hugging Face ZeroGPU is not a persistent training machine and does not make a full model family trainable by itself. Do not start paid HF Jobs or change Space hardware without a separately approved compute plan.

## Hugging Face Space

Space runtime files are maintained in `hf_space/`. The GitHub Actions deployment assembles the current root `aethrion/` package, support directories and model manifest before deployment. The Space's own README metadata is preserved.

The Space reports a capability as unavailable until the corresponding first-party model is trained, evaluated, released and installed with verified artifacts. Deterministic document utilities are not a trained DOC model.

## License and data rights

This repository does not grant rights to third-party training data. Verify source-specific terms before acquisition, redistribution or model training.
