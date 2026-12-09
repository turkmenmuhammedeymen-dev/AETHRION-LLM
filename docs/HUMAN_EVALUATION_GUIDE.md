# Human evaluation guide (TTS, VOCODER, IMAGE, CODE, DOCUMENT)

Some release benchmarks (MOS, intelligibility, FID-style quality, behavioural pass rate) cannot be measured honestly
by the automatic evaluator. They need real people or real test data. Nothing here releases a model; it only collects
evidence the owner can review.

1. Generate 20+ samples per model from the private checkpoint (Space owner-only preview or Codespaces).
2. Give each sample to at least 3 independent raters (not the model author). Use `data/human_eval/rating_template.csv`.
3. Rating scale: 1 = unusable, 3 = acceptable, 5 = natural/correct. `intelligible_yes_no` and `safe_yes_no` are required.
4. Keep raw audio/images/code outside the repository unless the owner has the right to publish them.
5. Compute the mean per model. Report n, mean and the lowest rating; small samples are weak evidence.
6. The owner records the thresholds in `release/decisions.json`; a model is released only through the existing
   fail-closed registry, and only when every registry-required benchmark is measured and passes.

Limits: ratings from a handful of friendly raters are not a safety audit. Never invent or back-fill ratings.
