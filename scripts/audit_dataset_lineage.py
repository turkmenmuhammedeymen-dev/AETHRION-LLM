#!/usr/bin/env python3
"""Read-only lineage metadata scanner for pinned Turkish text datasets.

This script never writes training data or prints sample text. It emits only
aggregate URL-host and corpus-label counts for source-lineage review.
Dependencies: datasets, huggingface_hub, requests.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from huggingface_hub import HfApi, hf_hub_url
import requests

COSMOS_REPO = "ytu-ce-cosmos/Cosmos-Turkish-Corpus-v1.0"
COSMOS_REVISION = "8c9a64084b6cc2665462971d860d599b574d82ea"
RAW_REPO = "serda-dev/turkish-raw-text-cleaned"
RAW_REVISION = "f9e3ae5bf7f30e5dddcb7d856fb9785795989c2c"


def normalized_host(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return "__missing_or_invalid__"
    try:
        host = (urlsplit(value.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return "__missing_or_invalid__"
    if not host:
        return "__missing_or_invalid__"
    return host[4:] if host.startswith("www.") else host


def scan_cosmos() -> dict:
    # Import lazily so the raw-only mode does not require the datasets package.
    from datasets import load_dataset

    stream = load_dataset(
        COSMOS_REPO,
        split="train",
        streaming=True,
        revision=COSMOS_REVISION,
    )
    hosts: Counter[str] = Counter()
    rows = 0
    for row in stream:
        hosts[normalized_host(row.get("url"))] += 1
        rows += 1
    return {
        "dataset": COSMOS_REPO,
        "revision": COSMOS_REVISION,
        "rows_scanned": rows,
        "distinct_hosts": len(hosts),
        "host_counts": dict(sorted(hosts.items())),
        "text_content_saved": False,
    }


def scan_raw_text() -> dict:
    api = HfApi()
    paths = sorted(
        path for path in api.list_repo_files(
            repo_id=RAW_REPO,
            repo_type="dataset",
            revision=RAW_REVISION,
        )
        if path.endswith(".jsonl") and "filtered-shard-" in path
    )
    if not paths:
        raise RuntimeError("No pinned JSONL shards found in the repository listing.")

    corpus_counts: Counter[str] = Counter()
    rows = 0
    malformed = 0
    files_scanned = 0

    for path in paths:
        url = hf_hub_url(
            repo_id=RAW_REPO,
            filename=path,
            repo_type="dataset",
            revision=RAW_REVISION,
        )
        with requests.get(url, stream=True, timeout=(20, 120)) as response:
            response.raise_for_status()
            for raw_line in response.iter_lines():
                if not raw_line:
                    continue
                try:
                    record = json.loads(raw_line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    malformed += 1
                    continue
                label = record.get("corpus")
                if not isinstance(label, str) or not label.strip():
                    label = "__missing_or_invalid__"
                corpus_counts[label.strip()] += 1
                rows += 1
        files_scanned += 1

    return {
        "dataset": RAW_REPO,
        "revision": RAW_REVISION,
        "files_scanned": files_scanned,
        "rows_scanned": rows,
        "malformed_lines": malformed,
        "distinct_corpus_labels": len(corpus_counts),
        "corpus_label_counts": dict(sorted(corpus_counts.items())),
        "text_content_saved": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("cosmos", "raw", "all"), default="all")
    parser.add_argument(
        "--output",
        default="reports/dataset_lineage/lineage_summary.json",
        help="Path for aggregate JSON output (no source text is stored).",
    )
    args = parser.parse_args()

    report = {
        "purpose": "read-only source-lineage metadata inventory; not a training approval",
        "results": {},
    }
    if args.target in ("cosmos", "all"):
        report["results"]["cosmos"] = scan_cosmos()
    if args.target in ("raw", "all"):
        report["results"]["turkish_raw_text_cleaned"] = scan_raw_text()

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Aggregate lineage report written to: {output}")
    print("No source text or training artifacts were written.")


if __name__ == "__main__":
    main()
