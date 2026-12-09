# AETHRION model quality audit — 2026-11-29

## Evidence boundary

This report records the measurements and observations supplied by the project owner in the review notes. They have not all been independently reproduced by CI. They are treated as current reported evidence, not as certified benchmark results.

The uploaded sample ZIP was separately inspected; its IMAGE, TTS/VOCODER and 3D findings are recorded in `GENERATED_SAMPLE_QUALITY_AUDIT_2026-11-29.md`.

## Model-by-model status

| Family | Owner-reported evidence | Current technical decision | Required next evidence |
|---|---|---|---|
| CHAT | Quality and safety gate not present; owner notes gate is waiting on SAFETY improvement | Not release-ready | Held-out conversation evaluation, refusal/over-refusal metrics, factuality and prompt-injection tests |
| CODE | 9 of 11 sample outputs were valid Python; unit-test pass rate not measured | Not release-ready | Execute generated code in an isolated test harness; report task success, test pass rate and security failures |
| RESEARCH | First retrieval result 0.795 versus untrained baseline 0.910 | Underperforms baseline | Reproduce retrieval metrics, compare identical splits and improve ranking before release |
| SAFETY | Accuracy 0.884; reported harmful-request miss rate 0.137 | Critical release blocker | Independent adversarial evaluation, per-category recall, false-negative reduction and calibration |
| VISION | 1.0 on a 28-example synthetic test | Insufficient evidence | Real held-out images, multiple domains, OCR/VQA/object understanding metrics |
| IMAGE | Requested color matched in 2/12 samples; output described as blurry | Not release-ready | Prompt/color/shape/position alignment, held-out image set, human visual ratings |
| ASR | Training loss reportedly fell from 24.84 to 2.28; no real-audio WER/CER | Not release-ready | Real consented speech evaluation, WER/CER by language/noise condition |
| TTS | Output described as crackly and unintelligible | Not release-ready | Blinded listening, intelligibility, pronunciation and MOS evaluation |
| VOCODER | Produces audio but reportedly cannot be used together with TTS | Integration blocker | End-to-end TTS→VOCODER test, sample-rate/mel contract and listening/ASR evaluation |
| 3D | Test loss reportedly improved from 1.149 to 0.142; Chamfer not measured | Not release-ready | Held-out Chamfer Distance, F-score, outlier/collapse tests and mesh validity |
| DOCUMENT | 0.999 on synthetic data | Insufficient evidence | Real held-out PDFs/DOCX, scanned pages, tables, layout and OCR tests |

## Cross-model blockers

1. A low training loss is not a task-quality result.
2. Synthetic test scores do not establish real-world generalization.
3. A model is not complete merely because a checkpoint file exists.
4. Each release must bind checkpoint, tokenizer/processor, source data, training report and evaluation report by hashes.
5. Model-specific safety gates must run before any user-visible output or external side effect.
6. The CHAT orchestrator must not advertise a specialist capability unless the specialist is actually loaded, evaluated and available.
7. EMAIL_AGENT is a task agent using native AETHRION inference and CONNECT. It is not an additional model family and must not be counted as model 12.

## Release rule

A family remains `not_release_ready` until it passes a reproducible held-out task benchmark, model-specific safety tests, artifact-integrity verification, integration tests and documented release review. No metric in this report alone authorizes release.
