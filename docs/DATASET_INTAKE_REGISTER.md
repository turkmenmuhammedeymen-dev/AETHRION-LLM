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


## Second-pass evidence review — 2026-12-11

This pass checked the pinned Hugging Face dataset cards, repository metadata and root file listings, plus the relevant Creative Commons and Turkish KVKK guidance. It is still a technical evidence review, not a legal opinion or a grant of rights. No dataset contents were downloaded for training, and no gated access was requested.

### Cross-cutting findings

- All six reviewed dataset revisions expose a repository-level license tag in their Hugging Face metadata/cards. The root file listings inspected did not show a separate top-level `LICENSE` file for these six repositories. The declared card license is evidence of what the publisher claims, not independent proof that the publisher controls every upstream work.
- Creative Commons BY 4.0 permits reuse, including commercial reuse, subject to attribution and other terms. BY-SA 4.0 adds ShareAlike conditions when adapted material is shared. Neither license automatically grants privacy, publicity, moral, trademark or other rights that may exist separately. See [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.en), [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.en) and the [BY-SA legal code](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en).
- KVKK's public notice explains that a person's data merely being publicly accessible does not by itself mean that the person made it public within the meaning of the law; the person's intent and purpose matter. See [KVKK — “Alenileştirme” public notice](https://www.kvkk.gov.tr/Icerik/6843/-ALENILESTIRME-HAKKINDA-KAMUOYU-DUYURUSU). The [KVKK special-category data guidance](https://www.kvkk.gov.tr/Icerik/8184/Ozel-Nitelikli-Kisisel-Verilerin-Islenmesine-Iliskin-Rehber) is also relevant where health, conviction or other sensitive details occur.

### Source-specific evidence and updated holds

#### 1. MoganAI Turkish Synthetic Documents

- Pinned card revision: `d1841c6012f63654f783f7f35ec7e5ee71ce57b8`; card declares CC BY 4.0.
- The card describes 200,000 synthetic Turkish document images and states that names, addresses and numbers are generated, with checksum-invalid national ID, tax ID and IBAN-like values. It describes Faker, Jinja, Playwright and Augraphy in its generation process.
- The card says there is only one split and recommends seed-based splitting. This is a data-quality/evaluation concern, not a license clearance.
- The card mentions Google Fonts but does not identify the exact font files/versions in the reviewed text. The root listing did not show a separate LICENSE file.
- **Hold:** keep as a limited DOC/VISION pipeline candidate only. Before use, verify the original publisher's rights, retain attribution, inspect the generation code and font inventory/licenses, validate that samples are synthetic, and create seed/template-disjoint splits. Do not use as general CHAT pretraining by default.

#### 2. Cosmos Turkish Corpus

- Pinned card revision: `8c9a64084b6cc2665462971d860d599b574d82ea`; card declares CC BY 4.0.
- The card says the corpus was collected from Turkish websites, including forums, news sources and Wikipedia. It includes `url` and `text` fields, says URL-based deduplication was applied, and explicitly notes that content-level deduplication/filtering may still be needed.
- The card does not provide a source-by-source rights schedule for every collected page. The presence of URLs makes a domain/source inventory technically possible, but it has not yet been completed.
- **Hold:** quarantine. Build a URL/domain inventory, review each source's terms and content rights, identify and isolate any incompatible or ShareAlike material, inspect personal/sensitive data, and perform content-level deduplication before reconsideration.

#### 3. Turkish Raw Text Cleaned

- Pinned card revision: `f9e3ae5bf7f30e5dddcb7d856fb9785795989c2c`; card declares MIT.
- The card says this is a cleaned derivative of several Turkish NLP Suite sources, including web text, general writing, news-like content, blogs and other text. It explicitly warns that upstream copyright and license restrictions may remain.
- The schema retains `corpus` and `original_id`. A small read-only sample from the pinned shard showed `corpus: "oscar"`; this is a sample observation, not a complete enumeration of all corpus values.
- The card's MIT tag does not, by itself, prove that upstream rights can be relicensed under MIT. The root file listing contains many JSONL shards but no separate top-level LICENSE file.
- **Hold:** quarantine. Enumerate every `corpus` value, map all rows/shards to exact upstream datasets and revisions, review each upstream license and source terms, and run privacy/takedown and content checks. Do not rely on the MIT tag alone.

#### 4. BellaTurca and its component corpora

- Pinned parent revision: `05097c1469d4c96780bdd18ec64c7948d9ecf771`; parent card declares CC BY-SA 4.0. The inspected component cards also declare CC BY-SA 4.0.
- **AkademikDerlem** (`fc9faa76c5194eae2e62543f04c353e92056bf4b)) includes articles/abstracts, medical articles/abstracts and Bilkent course creative writing. Its card identifies YÖK Açık Erişim and DergiPark among source channels and includes URLs/PDF URLs for some records. Rights must be checked at the article/document level; an open-access platform does not mean every item has identical terms.
- **OzenliDerlem** (`539fc60c4565fc556fbb5b1dab6cb872e7fb5db6)) has 11 subcorpora. Its card says the Havadis news subset includes 11 named newspaper outlets, while the other subsets are drawn from at least 50 handpicked websites each. Some subsets include comments. Source-level terms, publisher rights, comments and personal data need review.
- **ForumSohbetleri** (`eba610eec21598d1c32c066938ebb5770ffc8a87)) has 11 forum subsets, including DonanımHaber, Kadınlar Kulübü, Memurlar.net and others. Its card describes forum threads/posts. Public forum visibility does not establish a blanket right to repurpose every post for model training; privacy and platform terms need separate review.
- **temiz-OSCAR** (`56c8c850e6b8c69b6cd5a5260efa92f08c38365b)) is derived from four OSCAR releases. Its upstream source rights and the applicable version-specific terms must be mapped.
- **temiz-mC4** (`5ff8a2aad8628e6b0705593002251cab546da99b)) is described as a cleaned Turkish split of CulturaX, itself derived from mC4/web crawl data. The upstream chain and terms need to be verified.
- CC BY-SA 4.0 allows commercial use when its terms are met, but requires attribution and ShareAlike for shared adapted material. How those obligations apply to trained weights, adapters, datasets and downstream distribution is a legal question that must be reviewed before any commercial or public release.
- **Hold:** keep the entire parent collection quarantined and evaluate each component separately. Do not treat the parent card's license as a blanket clearance for all underlying web, news, forum, academic and crawl content.

#### 5. Turkish Court Decisions

- Pinned card revision: `e9062174adcdee8386b94cebd01df7264268e86b`; card declares CC0 1.0.
- The card describes 11,045,085 decisions collected from public court search systems and says certain identifiers (national ID, IBAN, card number, telephone and email) are masked. The schema retains full decision text, court, docket identifiers and dates; the masking claim is not a claim that every person is anonymized.
- A separate research discussion of this corpus describes it as masked rather than anonymized and notes that party names remain in the published decisions: [research discussion](https://www.mdpi.com/2078-2489/17/12/1200). This is a secondary source and should be checked against actual samples and official sources.
- The dataset publisher's FSEK/CC0 explanation is a publisher statement, not an independent legal opinion. Copyright status and personal-data processing are separate questions. KVKK's public-data notice means public availability alone should not be treated as a universal permission for unrelated processing purposes.
- **Hold:** quarantine. Obtain independent Turkish legal/privacy review; inspect representative records for names, health, conviction and other sensitive details; define data minimization, access restrictions, retention, deletion and model memorization controls. Do not train CHAT or publish derived outputs from this source until the review is signed off.

#### 6. YodaLingua Turkish

- Pinned card revision: `1ec63b8c9ec68eaffe74ca8326c4045514809c6b`; card declares CC BY 4.0 and the repository metadata reports manual gating.
- The card describes 56,422 audio/transcript pairs, 163 hours and 2,255 speaker IDs. Its access prompt directs users to contact the publisher for access; the actual gated access conditions were not available in the reviewed public card.
- The public card's statement that commercial use is allowed is not independent evidence of each speaker's consent, the original recording chain, transcript rights, voice/personality rights or a workable withdrawal process.
- **Hold:** do not request gated access, download or use the audio until the dataset publisher provides written terms and evidence covering speaker consent for ASR/TTS/model training and the intended commercial scope, rights in the recordings/transcripts, speaker-ID treatment, retention and withdrawal/deletion.

### Updated decision

- Approved for training: **none**.
- MoganAI synthetic documents: conditional technical candidate only; not approved for training.
- Cosmos, Turkish Raw Text Cleaned, BellaTurca (all components), Turkish Court Decisions and YodaLingua: remain quarantined/pending.
- No training manifest, approval flag, artifact or dataset content was changed by this review.
- The next required evidence is a complete source-lineage inventory for Cosmos, Turkish Raw Text Cleaned and BellaTurca, plus written rights/consent evidence and a signed human legal/privacy decision for the relevant sources.


## Third-pass source-lineage detail — 2026-12-11

This pass read the pinned BellaTurca parent card and the public cards for its five named component repositories. It also compared the parent card's declared configurations with the parent repository's file tree. This is a technical source map only; no legal clearance is implied.

### BellaTurca: component-level findings

- **Parent-card/configuration mismatch:** the parent README describes five collections and links ForumSohbetleri as a separate repository. Its front matter lists Kitaplar under dataset_info, but Kitaplar is absent from the declared loadable configs and was not present as a folder in the inspected parent tree. The prose says the book corpus was excluded due to copyrighted material. Treat the Kitaplar metadata entry as stale/inconsistent metadata, not as evidence that books are part of the published parent files. Reconfirm against the exact pinned revision before any use.
- **AkademikDerlem:** the card lists five components: makaleler, akademik-ozetler, medikal-makaleler, medikal-ozetler and Bilkent course writings. It names YÖK Açık Erişim and DergiPark as source channels for academic abstracts and provides article URLs/PDF URLs in records. This is not a per-item license manifest. Each item’s actual publication license, author/publisher permissions and any medical/patient information need review; “open access” alone is not a uniform reuse license.
- **OzenliDerlem:** the card lists 11 topical components. It states that Havadis includes 11 named newspaper outlets (CNN Türk, Habertürk, Hürriyet, Milliyet, NTV Haber, Posta, Sabah, Sözcü, Star, T24 and Takvim); other subsets are said to come from at least 50 curated websites each. The card does not supply a complete domain-by-domain permission schedule in the reviewed text. Some categories include user comments/reviews. Require a complete URL/domain inventory, source terms and item-level rights evidence.
- **ForumSohbetleri:** the separate card lists 11 forum sources: Donanım Arşivi, DonanımHaber, Forumum, İyiNet, Kadınlar Kulübü, Memurlar, Tahribat, Technopat Sosyal, TürkiyeForum, Wardom and Wmaracı. Records contain thread URLs and arrays of individual posts. These are user-generated contributions; public visibility and a collection-level CC BY-SA tag do not establish consent or the rights of every poster. Require forum terms, crawl authorization/rights evidence, privacy review and a takedown/removal process. Keep excluded.
- **temiz-OSCAR:** the card lists four upstream OSCAR releases: OSCAR 2019, 2109, 2201 and 2301. The dataset card describes them as cleaned web crawls. Pin each upstream release and verify its applicable terms and source chain; the child collection’s CC BY-SA tag does not by itself resolve every crawled page's rights.
- **temiz-mC4:** the card identifies uonlp/CulturaX as its source and describes the data as a cleaned Turkish split of CulturaX, itself based on mC4/web-crawl data. Pin the exact CulturaX revision and follow its upstream mC4 lineage and terms. The card's example shows concatenated web/news text with named public figures; this reinforces the need for content-quality, source attribution and privacy review.

### Cosmos: source inventory limitation

The pinned Cosmos card reports 9,075,453 rows, url and text fields, and collection from websites including forums, news and Wikipedia. The reviewed card and repository metadata do not provide a complete source-domain rights schedule. A complete host inventory and source-level terms review requires scanning the corpus URL column; that full-corpus scan has not been performed in this pass. Do not treat the top-level CC BY 4.0 tag as blanket proof of upstream rights.

### Turkish Raw Text Cleaned: lineage inventory limitation

The pinned card documents corpus and original_id fields and warns that upstream license restrictions may remain. A previously inspected sample row had corpus: "oscar", but this is not an exhaustive list of values. A complete corpus-value frequency table and row/shard-to-upstream mapping requires scanning all published shards; that scan has not been performed in this pass. Do not infer that the MIT tag can relicense upstream material.

### Technical next steps and owner decisions

**Engineering-side work still required:** (1) build a reproducible, read-only URL-host inventory for Cosmos; (2) scan all Turkish Raw Text shards for distinct corpus values and counts; (3) map those values to exact upstream dataset revisions and licenses; (4) record the exact upstream revision/terms for each BellaTurca component; and (5) add source-disjoint deduplication and privacy-review results before reconsideration.

**Human-side decisions required after the evidence packet is assembled:** obtain written rights/permission evidence where applicable; decide whether CC BY-SA obligations are acceptable for the intended model weights/adapters and distribution; review personal/sensitive data and platform/user-generated content; document any required consent or legal basis; and record a named adult/qualified reviewer, date, scope and decision.

**Status unchanged:** no source is approved for training. Cosmos, Turkish Raw Text Cleaned and every BellaTurca component remain quarantined/pending. No data was downloaded for training, no training was started, and no manifest or approval flag was changed by this pass.


### Reproducible read-only full-corpus inventory utility

A read-only scanner is included at [scripts/audit_dataset_lineage.py](../scripts/audit_dataset_lineage.py). It is designed to:
- stream the pinned Cosmos split and aggregate normalized URL-host counts;
- stream the pinned Turkish Raw Text JSONL shards and aggregate row counts by the corpus label;
- write only aggregate metadata (no source text, no training files, no approval flags).

Run it in an environment with Python plus the packages datasets, huggingface_hub and requests installed:
- Cosmos only: `python scripts/audit_dataset_lineage.py --target cosmos`
- Turkish Raw Text only: `python scripts/audit_dataset_lineage.py --target raw`
- Both: `python scripts/audit_dataset_lineage.py --target all`

The default output is `reports/dataset_lineage/lineage_summary.json`. A full scan may transfer substantial public dataset data (Cosmos is listed as 22.8 GB and the Raw Text repository as 25.2 GB); do not run it on a metered connection or without sufficient storage/network allowance. The script itself streams and stores only aggregate output, but network transfer still occurs. Review the resulting host/label inventory before mapping upstream terms. This scan is not a license or privacy approval.
