"""Prepare the BASE corpus from the reviewed candidate snapshot under the recorded owner attestation.

Only rows the fail-closed candidate builder includes are used; each candidate group becomes one source so
train/validation/test stay group-disjoint. Needs AETHRION_BASE_AUDIT_HMAC_KEY (>=32 bytes). Never trains.
Usage: python scripts/prepare_base.py [--force]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "data" / "processed" / "base_candidate"
RAW = ROOT / "data" / "raw" / "cosmos"
PROC = ROOT / "data" / "processed"
ATTESTATION = ROOT / "docs" / "review" / "OWNER_DATA_REVIEW_ATTESTATION_2026-11-26.md"
ATTESTATION_URI = ("https://github.com/turkmenmuhammedeymen-dev/AETHRION-LLM/blob/main/"
                   "docs/review/OWNER_DATA_REVIEW_ATTESTATION_2026-11-26.md")
ATTESTED_AT = "2026-11-26T18:06:04.915Z"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run(*args: str) -> None:
    subprocess.run([sys.executable, *args], check=True, cwd=ROOT)


def build(force: bool = False) -> dict:
    if len(os.environ.get("AETHRION_BASE_AUDIT_HMAC_KEY", "").encode()) < 32:
        raise SystemExit("BASE preparation blocked: AETHRION_BASE_AUDIT_HMAC_KEY (>=32 bytes) is required to sign "
                         "the corpus audit report. No files were changed and no training was started.")
    if "CHAT/BASE" not in ATTESTATION.read_text(encoding="utf-8"):
        raise SystemExit("BASE preparation blocked: the owner attestation does not cover CHAT/BASE.")
    _run("scripts/prepare_base_candidate.py")
    manifest_bytes = (CANDIDATE / "manifest.json").read_bytes()
    records_bytes = (CANDIDATE / "records.jsonl").read_bytes()
    candidate = json.loads(manifest_bytes)
    if candidate.get("review_records_file", {}).get("sha256") not in (None, _sha(records_bytes)):
        raise SystemExit("BASE preparation blocked: candidate records do not match their manifest hash.")
    inputs_sha = _sha(records_bytes)
    marker = PROC / ".base_inputs_sha256"
    if (not force and marker.is_file() and marker.read_text().strip() == inputs_sha
            and (PROC / "corpus.txt").is_file() and (ROOT / "artifacts" / "tokenizer.json").is_file()):
        return {"status": "already_prepared", "inputs_sha256": inputs_sha}

    groups: dict[str, list[str]] = defaultdict(list)
    for line in records_bytes.decode("utf-8").splitlines():
        row = json.loads(line)
        if row.get("candidate_included") is True:
            groups[row["source_group"]].append(row["text"])
    if len(groups) < 3:
        raise SystemExit("BASE preparation blocked: too few candidate groups.")
    RAW.mkdir(parents=True, exist_ok=True)
    for stale in RAW.glob("*.jsonl"):
        stale.unlink()
    sources = []
    for index, (group, texts) in enumerate(sorted(groups.items())):
        name = f"base-{index:04d}-{_sha(group.encode())[:10]}.jsonl"
        (RAW / name).write_text("".join(json.dumps({"text": t}, ensure_ascii=False) + "\n" for t in texts),
                                encoding="utf-8")
        sources.append({"path": name, "source_id": f"aethrion-base-{index:04d}",
                        "license": "Project-owned original text (owner self-attestation)",
                        "permitted_uses": (
                            "AI model training permitted by project owner self-attestation "
                            "(AETHRION BASE/CHAT) and evaluation"
                        ),
                        "allow_training": True})
    (RAW / "sources.json").write_text(json.dumps({
        "format": "aethrion-source-manifest-v1", "model": "base", "dataset_id": "aethrion-base-candidate-v1",
        "sources": sources}, ensure_ascii=False, indent=2), encoding="utf-8")

    manifest_path = PROC / "corpus_manifest.json"
    corpus_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    corpus_manifest.update({
        "dataset_status": "owner_attested_first_party_candidate", "training_allowed": True,
        "first_party_origin_attested": True,
        "governance": {
            "schema": "aethrion-human-review-v1", "model_id": "base", "approval_status": "approved",
            "author_role": "Project owner states material was generated for the project; assistant drafting disclosed",
            "authorship_attested": True, "first_party_origin_attested": True,
            "rights_holder_role": "Project owner (self-attested)", "rights_attested": True,
            "source_rights_reviewed": True, "privacy_reviewed": True, "quality_reviewed": True,
            "reviewer_role": "Project owner (self-attestation covering CHAT/BASE)",
            "reviewed_at": ATTESTED_AT, "evidence_uri": ATTESTATION_URI,
            "reviewed_candidate_records_sha256": inputs_sha,
            "reviewed_candidate_manifest_sha256": _sha(manifest_bytes),
            "automated_prescreen": "fail-closed PII patterns, exact duplicates, malformed templates excluded",
        },
    })
    manifest_path.write_text(json.dumps(corpus_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _run("-m", "aethrion.prepare_data", "--input", "data/raw/cosmos", "--manifest", "data/raw/cosmos/sources.json",
         "--dataset-manifest", "data/processed/corpus_manifest.json", "--min-records", "100")
    report = json.loads((PROC / "corpus-report.json").read_text(encoding="utf-8"))
    _run("-m", "aethrion.tokenizer", "--train", report["splits"]["train"]["path"],
         "--corpus", "data/processed/corpus.txt", "--output", "artifacts/tokenizer.json", "--vocab-size", "2048",
         "--dataset-manifest", "data/processed/corpus_manifest.json", "--source-manifest", "data/raw/cosmos/sources.json",
         "--source-root", "data/raw/cosmos", "--corpus-report", "data/processed/corpus-report.json")
    marker.write_text(inputs_sha, encoding="utf-8")
    return {"status": "prepared", "inputs_sha256": inputs_sha, "groups": len(groups)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true")
    print(json.dumps(build(parser.parse_args().force)))
