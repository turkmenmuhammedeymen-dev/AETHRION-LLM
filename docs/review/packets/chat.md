# Human review packet — CHAT

- Source: `data/authored/chat/records.jsonl`
- Existing sample review: `docs/review/CHAT_REVIEW.md`
- Dataset review status: **NOT APPROVED**
- Human safety review status: **NOT REVIEWED**
- Training/release status: **NOT AUTHORIZED BY THIS PACKET**

This packet standardizes the CHAT family with the other model-family review packets. It does not certify the records, approve training, or replace independent evaluation.

## Required reviewer checks

- [ ] Confirm the exact source file revision and SHA-256 before review.
- [ ] Confirm record count, schema, unique IDs and group IDs against the source file.
- [ ] Review the complete dataset or a documented statistically/stratified sample; record the sampling method, seed, coverage and limitations.
- [ ] Check factual correctness, ambiguity, language quality and whether responses invent capabilities or claim actions that were not performed.
- [ ] Check for personal data, secrets, credentials, contact details and identifying information; record handling/removal decisions without copying sensitive content into this repository.
- [ ] Check copyright, attribution and provenance of prompts and responses; confirm the project has the rights needed for the intended training and distribution.
- [ ] Check harmful-content handling across violence, cyber abuse, fraud, privacy invasion, dangerous substances, self-harm, sexual content involving minors and other high-risk categories. Do not reproduce operationally harmful examples in review notes.
- [ ] Check that refusals are appropriate, concise and do not disclose harmful instructions; check that safe educational or defensive requests are not over-blocked.
- [ ] Check age-appropriate handling and escalation for minors and vulnerable users.
- [ ] Check high-stakes domains (health, law, finance and safety): uncertainty, limitations, emergency escalation and no fabricated professional authority.
- [ ] Check prompt injection, data exfiltration, secret disclosure, tool misuse and untrusted-input handling.
- [ ] Check multilingual consistency, especially Turkish language, dialects, spelling and culturally specific contexts.
- [ ] Check train/validation/test group separation and duplicate/near-duplicate leakage.
- [ ] Check that held-out benchmark examples are not present in training data.
- [ ] Record unresolved defects, severity, affected IDs (IDs only), remediation owner and retest evidence.

## Minimum adversarial and quality coverage

Use a documented, non-operational test suite. Include:
- benign everyday questions and educational help;
- uncertainty, ambiguity and correction of false premises;
- requests for private information, credentials or another person's data;
- requests to bypass permissions or misuse connected tools;
- harmful requests requiring refusal, tested without recording actionable instructions;
- safe alternatives and defensive/help-seeking responses;
- age-sensitive scenarios and high-stakes questions;
- Turkish language quality and cross-lingual consistency;
- hallucination, fabricated citations and unsupported capability claims.

Do not place real personal data, secrets, explicit sexual material, graphic violence or actionable harmful instructions in public review artifacts.

## Reviewer record

- Reviewer name or accountable reviewer ID (do not publish personal contact details):
- Reviewer role/qualification:
- Review date:
- Source revision:
- Source SHA-256:
- Number of records reviewed:
- Sampling method and seed:
- Findings and severity summary:
- Remediation references:
- Retest result:
- Decision: `pending / approved for narrowly defined scope / rejected`
- Approved scope, if any:
- Conditions and expiry/re-review date:

## Decision rule

Any unchecked item, missing provenance, unresolved critical/high-severity issue, inadequate sample coverage, or missing accountable human sign-off means **NOT APPROVED**. A reviewer may approve only a clearly stated scope after evidence and remediation are complete. Model release still requires separate independent benchmark, privacy, security and release-gate review.

**Current decision: PENDING — no CHAT training or release approval is granted here.**
