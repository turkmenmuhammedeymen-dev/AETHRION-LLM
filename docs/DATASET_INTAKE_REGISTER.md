# AETHRION-LLM Dataset Intake Register

**Review snapshot:** 2026-12-11  
**Purpose:** engineering intake and evidence tracking; not legal advice or legal clearance.  
**Default rule:** no dataset is approved for training until its exact revision, upstream rights, privacy posture, intended use and required human review are documented. Public availability or a Hub license tag is not sufficient.

## Status vocabulary

- `pending`: evidence or human review is incomplete; do not train.
- `approved`: only after documented source-level rights and privacy review, with reviewer and date recorded.
- `rejected`: incompatible rights or unacceptable risk for the proposed use.
- `quarantined`: operational hold; represented as `pending` in the status field until a final human decision.

**Current approved sources: none.** The records below are preliminary card-level triage only. No dataset download or training use is authorized by this register.

## Source register

| Dataset | Exact reviewed revision | Publisher-stated license | Status | Current disposition | Main outstanding evidence |
|---|---|---|---|---|---|
| [moganai/turkish-synthetic-documents](https://huggingface.co/datasets/moganai/turkish-synthetic-documents) | `d1841c6012f63654f783f7f35ec7e5ee71ce57b8` | CC BY 4.0 | `pending` | Candidate for DOC/VISION pipeline validation only; not general text pretraining | Verify original creator's authority and retained license text; inspect generation source/code and sample shards; confirm Google Fonts font licenses; check image/text alignment and split by template/seed. |
| [ytu-ce-cosmos/Cosmos-Turkish-Corpus-v1.0](https://huggingface.co/datasets/ytu-ce-cosmos/Cosmos-Turkish-Corpus-v1.0) | `8c9a64084b6cc2665462971d860d599b574d82ea` | CC BY 4.0 | `pending` | Quarantined; exclude from training | Identify and map every upstream domain/source and its terms, especially news, forums and Wikipedia; verify authority to license each record; inspect personal data and content-level duplicates; retain attribution and modification data. |
| [serda-dev/turkish-raw-text-cleaned](https://huggingface.co/datasets/serda-dev/turkish-raw-text-cleaned) | `f9e3ae5bf7f30e5dddcb7d856fb9785795989c2c` | MIT tag | `pending` | Quarantined; exclude from training | Map `corpus` values and `original_id` records to each upstream source; obtain each upstream license and permission; establish whether MIT can validly cover the derivative collection; run PII and content review. |
| [turkish-nlp-suite/BellaTurca](https://huggingface.co/datasets/turkish-nlp-suite/BellaTurca) | `05097c1469d4c96780bdd18ec64c7948d9ecf771` | CC BY-SA 4.0 | `pending` | Separate ShareAlike quarantine; exclude from default/commercial training pool | Review each component separately (AkademikDerlem, OzenliDerlem, ForumSohbetleri, temiz-OSCAR, temiz-mC4); verify upstream permissions, forum/web terms and ShareAlike obligations for model weights and distribution. |
| [mrfg/turkish-court-decisions](https://huggingface.co/datasets/mrfg/turkish-court-decisions) | `e9062174adcdee8386b94cebd01df7264268e86b` | CC0 tag | `pending` | Quarantined; exclude from training | Independent legal review of source rights and CC0 authority; inspect actual samples for names, sensitive facts and re-identification risks; validate masking, retention and removal process. Publisher's legal explanation is not independent clearance. |
| [Thomcles/YodaLingua-Turkish](https://huggingface.co/datasets/Thomcles/YodaLingua-Turkish) | `1ec63b8c9ec68eaffe74ca8326c4045514809c6b` | CC BY 4.0 tag; manual gated access | `pending` | Do not request/download/use until terms and permissions are confirmed | Obtain access under provider terms; verify original recording rights, explicit speaker consent for ML training and commercial use, voice/personality rights, transcript rights, withdrawal/deletion process and speaker-ID handling. |

## Evidence captured from the reviewed dataset cards

### 1. Turkish Synthetic Documents
The mirrored card says the original dataset is by MoganAI and the VeriPazarı repository is an archive/translation. It describes 200,000 synthetic document images, generated fields and QA pairs, and says no real people or businesses are represented. It also states there is one split and suggests seed-based splitting. These are publisher statements, not independently verified facts. Review the original MoganAI revision before any use. The stated use case is document/image understanding, not general chat pretraining.

### 2. Cosmos Turkish Corpus
The card describes approximately 15B tokens collected from Turkish websites, forums, news and Wikipedia. It reports URL-based deduplication and says content-level deduplication/filtering may still be needed. A single CC BY 4.0 repository tag does not establish the rights for every upstream page. Wikipedia text and any other ShareAlike or restricted content must be identified and isolated.

### 3. Turkish Raw Text Cleaned
The card describes a derivative of sources published under the Turkish NLP Suite and explicitly warns that upstream copyright/license restrictions may remain. It retains `corpus` and `original_id` fields, which should be used to build a source-by-source lineage map before reconsideration. The MIT tag alone is not sufficient.

### 4. BellaTurca
The card states CC BY-SA 4.0 and describes multiple distinct subcorpora, including academic publications/theses, curated websites, forums, OSCAR and mC4-derived text. The card also says a book corpus was excluded due to copyrighted material. Treat each component as a separate intake; do not assume the top-level tag resolves all upstream rights or downstream model-distribution obligations.

### 5. Turkish Court Decisions
The card states CC0 and describes public court decisions with several identifier types masked. It also presents its own interpretation of Turkish law. Neither the CC0 tag nor that explanation independently resolves privacy, sensitive personal data, re-identification, source terms or the publisher's authority to dedicate the collection. Human legal/privacy review is required.

### 6. YodaLingua Turkish
The card states CC BY 4.0, manual access, 56,422 audio/transcript pairs and 2,255 speaker IDs. The card's commercial-use statement does not by itself prove that every speaker and recording has consented to the intended model-training and commercial uses. No access-control bypass or scraping is permitted.

## Required evidence before changing any record to approved

1. Pin the exact dataset revision and retain the complete dataset card, license text and any terms of service.
2. Identify the actual rights holder for each source component and document the chain of permission; repository-level tags are not enough for mixed or derivative corpora.
3. Record source URLs, acquisition date, file inventory, sizes and SHA-256 hashes.
4. Record attribution, notice, modification, ShareAlike and redistribution obligations.
5. Perform privacy review for personal/sensitive data, consent, speaker/voice rights, re-identification risk and a workable removal process.
6. Confirm the intended model family and use. A source suitable for DOC/VISION testing is not automatically suitable for CHAT pretraining.
7. Run quality, duplicate, contamination, safety and source-disjoint split checks.
8. Record the human reviewer's name/role, evidence links, decision, scope and date. Do not set `approved` based only on automated checks.

## Decision log

No source has received legal approval or been approved for training as of this snapshot. Update a record only with new evidence and an attributable human decision. Keep rejected or quarantined data out of training manifests and artifact publishing.
