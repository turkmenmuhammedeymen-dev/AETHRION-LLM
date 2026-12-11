# Dataset human review checklist

**Purpose:** collect the human decisions that engineering cannot make. This checklist is not legal advice, does not grant rights, and does not approve training by itself.

**Current rule:** every source remains `pending` and excluded from training until the evidence and review below are complete. Do not download gated material, start training, or change manifest approval flags as part of filling this checklist.

## Who should review

- A parent/guardian should be involved because the project owner is under 18.
- Copyright/licensing questions should be reviewed by a qualified adult or legal professional familiar with the intended use and distribution.
- Personal-data, sensitive-data, voice and privacy questions should be reviewed by a qualified privacy professional where needed.
- The project owner may collect public documentation and record technical facts, but should not self-certify legal clearance.

Do not commit identity documents, private correspondence, speaker details, personal data, or confidential legal advice to this repository. Store any permission evidence securely and record only a non-sensitive reference/summary here.

## Common questions for each source

For each source, the reviewer should record **Yes / No / Unclear** and a short reason for:

1. Is the named publisher the rights holder, or does it have documented authority to license every included component?
2. Does the license permit the intended model-training use, including commercial use if that is a possible future use?
3. Are attribution, notice, modification, ShareAlike and redistribution obligations understood and technically satisfiable?
4. Are platform terms, website terms, database rights and any contractual restrictions compatible with collection and training?
5. Are personal or sensitive data present? If so, is there a valid legal basis, data minimization, retention limit and removal process?
6. Are speaker/author/participant consents required, and do the available records cover machine-learning training and the intended distribution?
7. Can the project honor correction, deletion, withdrawal and takedown requests, including downstream artifacts where applicable?
8. Is the source appropriate for the specific model family and task, rather than merely technically readable?

A “Yes” must be backed by evidence. “Unclear” means keep the source pending/quarantined. A “No” means exclude the affected source/component unless a lawful, documented alternative is established.

## Source-specific review

### 1. MoganAI Turkish Synthetic Documents

- Intended scope: limited DOC/VISION pipeline validation; not general CHAT pretraining.
- Verify the original publisher and its authority to license the exact pinned revision.
- Confirm the CC BY 4.0 attribution/notice requirements and retain the license text.
- Confirm generated examples do not contain real personal/business data and inspect the generation code.
- Identify exact Google Fonts files and verify their licenses.
- Decision: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome: `pending / approved for limited scope / rejected`
- Scope and conditions:

### 2. Cosmos Turkish Corpus

- Intended scope: no training until source-by-source review.
- Require a complete URL-host inventory and map every material source group to its own terms/license.
- Specifically isolate news, forum, Wikipedia and any ShareAlike/restricted material.
- Review content-level duplicates, personal/sensitive data and takedown feasibility.
- Confirm the collector/publisher had authority to license each included source.
- Decision: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome: `pending / approved for named subset only / rejected`
- Exact approved subset, if any:

### 3. Turkish Raw Text Cleaned

- Intended scope: no training until all `corpus` labels and upstream revisions are mapped.
- Require a complete corpus-label inventory and mapping from `original_id`/shards to upstream sources.
- Review each upstream license independently; do not assume the repository MIT tag overrides upstream terms.
- Review personal/sensitive data, duplicates and removal/takedown process.
- Decision: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome: `pending / approved for named subset only / rejected`
- Exact approved subset, if any:

### 4. BellaTurca (review each component separately)

Do not approve the parent dataset as a single unit. For every component, record its exact revision, upstream sources, license, rights evidence, privacy findings and intended model scope.

- **AkademikDerlem:** verify publication-level licenses and permissions, including medical material.
- **OzenliDerlem:** verify each news/site source and any comments/reviews; retain a complete domain inventory.
- **ForumSohbetleri:** verify platform terms, collection authority, user-generated-content rights, privacy and removal process.
- **temiz-OSCAR:** verify each included OSCAR release and upstream web-source terms.
- **temiz-mC4:** verify CulturaX/mC4 lineage and exact upstream terms.
- Review CC BY-SA 4.0 obligations and obtain qualified advice on how they affect datasets, adapters, model weights and distribution.
- Decision for each component: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome per component: `pending / approved for named scope / rejected`
- Exact approved component and scope, if any:

### 5. Turkish Court Decisions

- Require independent review of the publisher's authority to apply CC0 to the exact records.
- Review actual records for names, health, conviction, family, financial and other sensitive details; masking identifiers is not the same as anonymization.
- Assess re-identification and memorization risks, lawful basis, data minimization, retention, access control and removal process.
- Decision: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome: `pending / approved for narrowly defined scope / rejected`
- Conditions and exclusions:

### 6. YodaLingua Turkish

- Do not request gated access or download audio until written terms and consent evidence are reviewed.
- Verify recording and transcript rights, speaker consent for ML training, ASR/TTS and any commercial use, and voice/personality rights.
- Verify speaker-ID handling, retention, withdrawal/deletion and downstream model mitigation.
- Decision: `pending`
- Evidence reference (non-sensitive):
- Reviewer role:
- Review date:
- Outcome: `pending / approved for named scope / rejected`
- Conditions and exclusions:

## Final sign-off

- All approved sources have exact pinned revisions and evidence references: `No`
- All upstream licenses/permissions are verified for the approved scope: `No`
- Privacy/consent review is complete for the approved scope: `No`
- Attribution/ShareAlike/redistribution obligations are documented: `No`
- Model-family suitability, deduplication and safety checks are complete: `No`
- Adult/qualified human review is recorded: `No`

**Do not change any source to `approved` until every applicable item is supported by evidence and the responsible adult/qualified reviewer has made and recorded the decision.** The final sign-off does not replace any separate institutional, contractual or legal requirement.
