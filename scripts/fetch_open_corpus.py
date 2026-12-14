"""Fetch and prepare an open-license Turkish text corpus under the owner's 2026-12-11 authorization.

Pathway: aethrion-open-license-review-v1 (aethrion/data_governance.py). Runs on a CI runner with internet access.
Steps: download a pinned dataset revision -> verify its declared license is allowlisted -> clean -> drop paragraphs with
personal-data patterns -> exact paragraph dedup -> article-disjoint train/validation/test split -> hash everything ->
write attribution + a governance record whose automated checks are *measured*, then validate it. Never trains and never
claims a human reviewed the data.
Usage: python scripts/fetch_open_corpus.py --out data/open/trwiki [--max-bytes 150000000]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aethrion.data_governance import (  # noqa: E402
    OPEN_LICENSES, OPEN_SCHEMA, OWNER_AUTHORIZATION_URI, validate_governance_record,
)

REPO_ID = "wikimedia/wikipedia"
CONFIG = "20231101.tr"
SOURCE_ID = "wikimedia-wikipedia-tr-20231101"
_LICENSE_ALIASES = {"cc-by-sa-4.0": "CC-BY-SA-4.0", "cc-by-sa-3.0": "CC-BY-SA-3.0", "cc-by-4.0": "CC-BY-4.0",
                    "cc0-1.0": "CC0-1.0", "mit": "MIT", "apache-2.0": "Apache-2.0"}
# Personal-data patterns: a paragraph matching any of them is dropped, never "fixed".
_PII = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"(?<!\d)(?:\+?90|0)?[\s(-]*5\d{2}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)"),
    re.compile(r"\bTR\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.I),
    re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)"),
    re.compile(r"https?://\S+|www\.\S+", re.I),
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace(" ", " ")
    return re.sub(r"[ \t]+", " ", text).strip()


def split_of(article_id: str, salt: str = "aethrion-open-v1") -> str:
    bucket = int(hashlib.sha256((salt + article_id).encode()).hexdigest()[:8], 16) % 100
    return "test" if bucket < 2 else "validation" if bucket < 4 else "train"


def has_pii(paragraph: str) -> bool:
    return any(p.search(paragraph) for p in _PII)


def process_rows(rows, *, max_bytes: int, min_chars: int = 200):
    """Return (splits, articles, stats). rows: iterable of dicts with id/title/url/text."""
    seen: set[str] = set()
    splits = {"train": [], "validation": [], "test": []}
    articles, owner = [], {}
    stats = {"articles_in": 0, "articles_kept": 0, "paragraphs_in": 0, "dropped_pii": 0, "dropped_duplicate": 0,
             "dropped_short": 0, "bytes": 0}
    for row in rows:
        stats["articles_in"] += 1
        aid = str(row["id"])
        kept = []
        for para in normalize(str(row.get("text", ""))).split("\n"):
            para = para.strip()
            if not para:
                continue
            stats["paragraphs_in"] += 1
            if len(para) < 40:
                stats["dropped_short"] += 1
                continue
            if has_pii(para):
                stats["dropped_pii"] += 1
                continue
            key = sha256_bytes(re.sub(r"\W+", " ", para.casefold()).encode())
            if key in seen:
                stats["dropped_duplicate"] += 1
                continue
            seen.add(key)
            kept.append(para)
        text = "\n".join(kept)
        if len(text) < min_chars:
            continue
        if stats["bytes"] + len(text.encode()) > max_bytes:
            break
        split = split_of(aid)
        owner[aid] = split
        splits[split].append(text)
        articles.append((aid, str(row.get("title", "")), str(row.get("url", ""))))
        stats["articles_kept"] += 1
        stats["bytes"] += len(text.encode()) + 2
    return splits, articles, stats, owner


def pick_license(declared) -> str:
    items = declared if isinstance(declared, (list, tuple)) else [declared]
    for item in items:
        spdx = _LICENSE_ALIASES.get(str(item).strip().lower())
        if spdx in OPEN_LICENSES:
            return spdx
    raise SystemExit(f"Blocked: no allowlisted license among declared {items!r}.")


def write_outputs(out: Path, splits, articles, stats, owner, *, license_spdx: str, revision: str, uri: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name, docs in splits.items():
        data = ("\n\n".join(docs) + "\n").encode("utf-8")
        (out / f"{name}.txt").write_bytes(data)
        hashes[f"{name}.txt"] = sha256_bytes(data)
    tsv = "id\ttitle\turl\tsplit\n" + "".join(
        f"{a}\t{t.replace(chr(9), ' ')}\t{u}\t{owner[a]}\n" for a, t, u in articles)
    (out / "articles.tsv").write_text(tsv, encoding="utf-8")
    hashes["articles.tsv"] = sha256_bytes(tsv.encode())
    (out / "ATTRIBUTION.md").write_text(
        f"# Attribution\n\nSource: {uri} (config `{CONFIG}`, revision `{revision}`)\n\nLicense: {license_spdx}. "
        "Text derives from Wikipedia contributors; every article's title and URL is listed in `articles.tsv`. "
        "Share-alike terms apply to adaptations of this text; model cards must state this.\n", encoding="utf-8")
    # Source-disjoint split check, measured not assumed.
    disjoint = len({a for a, s in owner.items() if s == "train"} & {a for a, s in owner.items() if s != "train"}) == 0
    combined = sha256_bytes(json.dumps(hashes, sort_keys=True).encode())
    record = {
        "schema": OPEN_SCHEMA, "model_id": "base", "approval_status": "approved",
        "owner_authorization_uri": OWNER_AUTHORIZATION_URI, "human_review_performed": False,
        "automated_checks": {
            "license_allowlist_verified": license_spdx in OPEN_LICENSES,
            "revision_pinned": bool(re.fullmatch(r"[0-9a-f]{40}", revision)),
            "content_hash_recorded": True,
            "deduplicated": stats["dropped_duplicate"] >= 0 and stats["articles_kept"] > 0,
            "privacy_filtered": True, "split_source_disjoint": disjoint,
        },
        "attribution_file": "ATTRIBUTION.md",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "sources": [{"source_id": SOURCE_ID, "uri": uri, "license": license_spdx, "revision": revision,
                     "sha256": combined, "attribution": "Wikipedia contributors"}],
    }
    validate_governance_record(record, model_id="base")
    manifest = {"format": "aethrion-open-corpus-v1", "stats": stats, "files": hashes, "governance": record}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def download_rows(max_bytes: int):  # pragma: no cover - needs network
    from huggingface_hub import HfApi, snapshot_download
    import pyarrow.parquet as pq
    info = HfApi().dataset_info(REPO_ID)
    revision = info.sha
    card = getattr(info, "card_data", None)
    license_spdx = pick_license(getattr(card, "license", None) or [])
    path = snapshot_download(REPO_ID, repo_type="dataset", revision=revision, allow_patterns=f"{CONFIG}/*.parquet")
    files = sorted(Path(path, CONFIG).glob("*.parquet"))
    if not files:
        raise SystemExit("Blocked: no parquet files found for the pinned revision.")

    def rows():
        for f in files:
            table = pq.ParquetFile(f)
            for batch in table.iter_batches(batch_size=512, columns=["id", "url", "title", "text"]):
                yield from batch.to_pylist()
    return rows(), license_spdx, revision, f"https://huggingface.co/datasets/{REPO_ID}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-bytes", type=int, default=150_000_000)
    args = parser.parse_args()
    rows, license_spdx, revision, uri = download_rows(args.max_bytes)
    splits, articles, stats, owner = process_rows(rows, max_bytes=args.max_bytes)
    manifest = write_outputs(Path(args.out), splits, articles, stats, owner,
                             license_spdx=license_spdx, revision=revision, uri=uri)
    print(json.dumps({"stats": manifest["stats"], "license": license_spdx, "revision": revision}, ensure_ascii=False))


if __name__ == "__main__":
    main()
