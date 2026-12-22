# Open-license data gap analysis (2026-12-22)

Scope: the pathway opened by `OWNER_DATA_REVIEW_AUTHORIZATION_2026-12-11.md`. The machine-readable register is
`data/open_license_sources.json`. This is a metadata review of declared licenses only: nothing has been downloaded,
prepared or trained on, and it is not a legal opinion.

| Model | What exists | Gap | Candidates in the register |
| --- | --- | --- | --- |
| BASE | Turkish Wikipedia fetch/prepare pipeline (`scripts/fetch_open_corpus.py`) | Single source, Turkish encyclopedic text only; no English or long-form text | Wikisource (tr), WikiText-103, Cosmopedia (synthetic) |
| CHAT | First-party authored rounds | Few Turkish instruction pairs | OASST2 (tr/en), Dolly-15k |
| CODE | None | No allowlisted code corpus verified | CodeAlpaca-20k, OpenCodeReasoning (provenance check) |
| RESEARCH | Wikipedia only | No QA / math reasoning data | SQuAD v2, GSM8K, MATH |
| DOCUMENT | None | DocLayNet is not allowlisted ("other") | SQuAD v2 (text QA only) |
| VISION / IMAGE | None | COCO and Visual Genome images are mixed-license | Fashion-MNIST (benchmark scale only) |
| 3D | None | Objaverse is ODC-By with mixed per-object licenses | none found |
| ASR / TTS / VOCODER | First-party only | Requires speaker consent | not applicable |
| SAFE | First-party only | Requires independent human review | not applicable |

Findings that block honest progress and cannot be fixed by code:

- VISION, IMAGE, DOCUMENT and 3D have no allowlisted corpus of useful size. Owner-authored images, scans and models, or
  a license decision by the owner, are needed.
- Share-alike sources (Wikipedia, WikiText, Dolly, SQuAD v2) oblige the model card to state the obligation.
- Synthetic sources (Cosmopedia, CodeAlpaca, OpenCodeReasoning) carry generator-model terms that the owner must review.
- Hugging Face Jobs returns 402, so preparation runs on the GitHub Actions runners (see `open-corpus.yml`).
