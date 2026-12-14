# Public Dataset Intake and Licensing Policy

**Status:** proposed engineering policy; not legal advice. This document does not itself approve any dataset for training.

## 1. Core rule

AETHRION-LLM may use externally authored datasets only after a source-by-source intake review. Public availability, a Hugging Face upload, a permissive repository-level license tag, or a dataset author's statement is not sufficient by itself to prove that every underlying record is reusable for model training and commercial deployment.

The project remains native-weight/native-inference: external datasets may be used as training material, but third-party pretrained model weights must not be relabeled as AETHRION weights.

## 2. License triage

| License / status | Intake decision |
|---|---|
| CC0 / verified public domain | Candidate for approval after source, privacy, provenance and quality checks. |
| CC BY 4.0 | Candidate after verifying the licensor had authority over the material; preserve creator, source URL, license URL, copyright notice and modification history where supplied. |
| MIT / Apache-2.0 / ODC-BY dataset tag | Candidate only after checking the dataset card and upstream source licenses. A repository tag does not automatically relicense third-party source content. |
| CC BY-SA (including Wikipedia text) | Quarantine in a separate corpus. Do not mix into the default training pool or distribute weights trained on it until a documented legal compatibility review determines the obligations for the intended model and distribution. |
| CC BY-NC, CC BY-ND, unknown, missing, conflicting or non-commercial-only terms | Reject for the default commercial product corpus unless the rights holder grants explicit compatible permission. |
| Gated or access-controlled data | Do not scrape or bypass access controls. Obtain access and review the provider's terms first. |

Wikipedia text is generally CC BY-SA 4.0. Reuse requires attribution and ShareAlike compliance; individual media files may have separate licenses. Keep Wikipedia in its own isolated intake partition until the project's intended weight licensing and distribution have been reviewed.

## 3. Required per-source evidence

Every source must have a machine-readable intake record containing:

- exact dataset/repository ID, immutable revision/commit and source URL;
- dataset owner, upstream source(s), collection method and source-level license evidence;
- license identifier and a retained copy/link of the applicable license text;
- attribution/citation fields and any ShareAlike or other conditions;
- acquisition date, file list, byte sizes and SHA-256 hashes;
- personal/sensitive data assessment, consent basis for speech/voice, and removal procedure;
- modality, language, domain, quality checks, deduplication and contamination checks;
- approved model families, intended use, reviewer identity and review timestamp.

If upstream provenance is incomplete, mark the source `quarantined`, not `approved`.

## 4. Privacy, quality and evaluation controls

- Exclude credentials, secrets, private messages, doxxing, personal identifiers and sensitive personal records.
- Public legal decisions are not automatically privacy-safe; named individuals and sensitive facts require a separate privacy review.
- Audio requires documented speaker/recording rights and consent for the intended training purpose. A license tag alone is not proof of speaker consent.
- Remove exact and near duplicates; preserve document/source grouping so related samples cannot leak across train/validation/test.
- Maintain a frozen, source-disjoint evaluation set. Never train on benchmark test answers.
- Run language, toxicity, malware/unsafe-code, factuality and modality-specific validators as appropriate.
- Do not fabricate approval flags or infer human review from automated checks.

## 5. Initial public-source triage (not training approval)

The following candidates were inspected at the dataset-card level on 2026-12-11:

| Dataset | Card metadata / stated scope | Initial disposition |
|---|---|---|
| `veripazari/turkish-synthetic-documents` | CC BY 4.0; 200,000 synthetic Turkish document images; card says generated fictional records and attributes original creator to MoganAI. | **First candidate for DOC/VISION pipeline validation only**, after verifying the original MoganAI card, source ownership, image/text alignment, and creating group-disjoint splits. Not a general language corpus. |
| `ytu-ce-cosmos/Cosmos-Turkish-Corpus-v1.0` | CC BY 4.0 tag; card describes about 15B tokens from websites, forums, news and Wikipedia. | **Quarantine pending source-level rights review.** The card itself notes URL-level rather than content-level deduplication; the mixed upstream sources need examination. |
| `serda-dev/turkish-raw-text-cleaned` | MIT tag; about 3.95M rows; card says derived from Turkish NLP Suite corpora and explicitly warns that upstream copyright/license restrictions may remain. | **Quarantine pending upstream license mapping.** MIT metadata is not enough to clear inherited material. |
| `turkish-nlp-suite/BellaTurca` | CC BY-SA 4.0 tag; large mixed corpus including academic, web-crawl and forum sources. | **Separate ShareAlike quarantine.** Review component licenses individually; do not import as one undifferentiated corpus. |
| `mrfg/turkish-court-decisions` | CC0 tag; large public-court-decision collection; card claims FSEK m.31 basis and describes identifier masking. | **Do not train pending legal/privacy review.** Public availability and a CC0 declaration do not remove privacy risks or independently validate the uploader's legal analysis. |
| `Thomcles/YodaLingua-Turkish` | CC BY 4.0 tag; 56,422 audio/transcript pairs; gated access; card describes speaker IDs. | **Do not use until access terms, upstream rights and explicit speaker consent are verified.** |

Dataset cards are claims by their publishers, not independent legal certification. Recheck the exact revision and all upstream sources before any download or training run.

## 6. Rollout plan

1. Add source records and an allowlist; default every new source to `quarantined`.
2. Approve one source at a time with human review and reproducible evidence.
3. Download only approved revisions; hash every source shard and preserve the intake manifest.
4. Run deduplication, PII/privacy filtering, language/quality checks and group-aware splits.
5. Train a small controlled pilot; record exact dataset hashes, tokenizer revision, code commit, GPU type, seed and training configuration.
6. Evaluate on held-out data and task-specific benchmarks; publish limitations and model cards.
7. Release only after independent safety review, artifact integrity verification and a human release decision.

## 7. References

- Wikimedia Foundation, CC BY-SA 4.0 license text: https://foundation.wikimedia.org/wiki/Legal:Text_of_the_Creative_Commons_Attribution-ShareAlike_4.0_International_License/en
- Wikimedia Commons reuse guidance: https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia/en
- Dataset cards are linked by their exact IDs in the table above.
