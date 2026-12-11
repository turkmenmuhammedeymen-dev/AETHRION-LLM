# Project-owner authorization — open-license internet data

**Recorded:** 2026-12-11 (Europe/Istanbul)  
**Project:** AETHRION-LLM repository and its designated Hugging Face Space only.  
**Source:** the project owner's written instruction in the project chat session on 2026-12-11: finding data on the
internet is authorized; "everything else is forbidden" stays forbidden ("internette veri bulma harici herşey
yasak, kapıyı o kadar aç").

## What this opens

Downloading, preparing and training on **third-party data from the internet**, only when every source:

1. carries a license on the code allowlist (`aethrion/data_governance.py: OPEN_LICENSES`): CC0-1.0, CC-BY-3.0/4.0,
   CC-BY-SA-3.0/4.0, MIT, Apache-2.0, BSD-2/3-Clause, ISC, Unlicense, PSF-2.0;
2. is fetched from a pinned revision over HTTPS with the content SHA-256 recorded;
3. is deduplicated, privacy-filtered and split source-disjoint, with the checks recorded as measured results;
4. ships an attribution file, and any share-alike (CC-BY-SA) obligation is stated in the model card.

The pathway covers `base`, `chat`, `code`, `research`, `document`, `vision`, `image` and `3d`.
It records `human_review_performed` honestly; it never claims a human reviewed data that no human reviewed.

## What stays forbidden (unchanged from 2026-11-17)

- Paid data acquisition, paid storage, and accepting provider click-through terms or gated-access agreements.
- Non-commercial-only or no-derivatives sources (e.g. ShapeNet, MS MARCO) and unknown/mixed-license sources.
- Private user chats, personal data, scraped content without an allowlisted license.
- Speech/speaker data (`asr`, `tts`, `vocoder`) and SAFE data: these still require speaker-consent and independent
  human safety review under the first-party pathway.
- Voice cloning, speaker impersonation, and modifying any other repository (including Vizyon2027).
- Releasing a model: release still needs the owner's write token, `release/decisions.json` and measured benchmarks.

## Compute

The owner also approved paid compute in the same session. Hugging Face Jobs returned `402 Payment Required` for this
account, so no paid job was started; training uses the GitHub Actions runners and the owner's Space.

This record is not a legal opinion or a license clearance certificate.
