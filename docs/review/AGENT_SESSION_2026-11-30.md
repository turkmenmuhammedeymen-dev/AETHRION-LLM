# Agent session — 2026-11-30

## Fixed
- CPU training `step=null / progress=unknown` root cause (stale pre-approval checkpoints refused on resume, failure swallowed): #185, #186. See `CPU_TRAINING_ROOT_CAUSE_2026-11-26.md`.
- Re-running training no longer fails for models already complete for the current approved dataset hash and `max_steps` (#238). Run 46440827319: 9 specialists skipped as complete.
- `--fresh-on-stale` had been dropped from the CPU workflow by a later rewrite; restored with a regression test (#239).
- RESEARCH overfitting: previous checkpoint had test loss 1.406 > baseline 1.338 and retrieval accuracy 0.79 below the untrained lexical baseline 0.91.
  Retrained (lr 1e-4, 150 steps; run 46442571485). Audit run 46443522555: accuracy 0.910, MRR 0.939 (untrained 0.933), recall@5 1.000, test loss 1.3345 vs baseline 1.3381.
  `evidence_of_learning` is still false: the gain over the lexical anchor is marginal.
- `scripts/codespaces_all.sh`: one-shot install, tests, family audit, BASE candidate build, resumable training, read-only evaluation.
- `docs/CONNECT_PROVIDERS.md`: removed duplicated env var/section; documented `AETHRION_EMAIL_AGENT_USER`.

## Current evaluation (audit run 46443522555, synthetic/pilot held-out data)
All 10 specialists: checkpoint integrity OK, training complete, NOT released.

## Still blocked (by design, not automatable)
- CHAT/BASE: `scripts/prepare_base.py` refuses because automatic owner attestation is disabled. The candidate corpus must be reviewed record-by-record by the owner before a training gate can open.
- Release: every model needs real-data evaluation, safety review and a human release decision.
- Specialist datasets are small pilot sets; metrics do not establish production quality.
- Skipped jobs in Actions are conditional jobs (training/cleanup only run on tagged commits or dispatch), not errors.
