# AETHRION-LLM model release decisions

`release/decisions.json` is intentionally a local, owner-authored runtime input. It is not committed because it contains release choices and reviewer attestations. The path is ignored by Git.

Current artifact audit: ten model training reports say `training_complete_not_released`, and their checkpoint SHA-256 sidecars match the reports. CHAT is `blocked`: its checkpoint sidecar hash differs from the training report, and its progress record says `interrupted`; do not release CHAT until its artifact chain is reconciled. The repository does not contain a real release decision file. Start from `decisions.example.json` only when a model has a verified training report and all dataset, privacy, rights, consent, evaluation, and safety reviews are complete. The example is deliberately empty and approves no model.

For each model proposed for release, the decision object must include:

- `karar: "yayin"`
- `esikler`: explicit thresholds for every required benchmark
- `independent_safety_review`: a separately completed record with `safety_reviewed: true`, matching `model_id`, an independent human reviewer identity different from the project owner, a reviewer role, timezone-aware ISO-8601 timestamp, and HTTPS evidence URI.

The code checks the structure and consistency of the declaration. It cannot authenticate the reviewer, prove their independence, or verify the truth of the evidence URI. A responsible human must actually conduct the review and retain genuine evidence. Never use the project owner's own release decision as the independent review.

The release command must not be run against models marked `not_trained`. The `--upload` option publishes artifacts to the Hugging Face Space; without it, the script only stages locally. Do not add `--upload` until training and review evidence are real and all checks pass.
