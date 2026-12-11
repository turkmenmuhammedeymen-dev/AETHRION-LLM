"""Read-only SHA-256 audit for locally available checkpoint artifacts and sidecars."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def audit(root: str | Path) -> dict[str, Any]:
    base = Path(root).resolve()
    results = []
    for checkpoint in sorted(base.rglob("checkpoint_last.pt")):
        resolved = checkpoint.resolve()
        try:
            resolved.relative_to(base)
        except ValueError:
            results.append({"path": str(checkpoint), "status": "blocked_path_escape"})
            continue
        if not resolved.is_file():
            continue
        actual = _sha256(resolved)
        sidecar = checkpoint.with_name(checkpoint.name + ".sha256")
        expected = None
        if sidecar.is_file():
            raw = sidecar.read_text(encoding="utf-8").strip().split()
            if raw and SHA256_RE.fullmatch(raw[0]):
                expected = raw[0]
        report_path = checkpoint.parent / "training_report.json"
        report_hash = None
        if report_path.is_file():
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
                candidate = report.get("checkpoint_sha256")
                if isinstance(candidate, str) and SHA256_RE.fullmatch(candidate):
                    report_hash = candidate
            except (OSError, UnicodeError, json.JSONDecodeError):
                pass
        statuses = []
        if expected is None:
            statuses.append("sidecar_missing_or_invalid")
        elif expected != actual:
            statuses.append("sidecar_mismatch")
        if report_hash is not None and report_hash != actual:
            statuses.append("training_report_mismatch")
        if not statuses:
            statuses.append("sha256_verified_against_sidecar")
        results.append({
            "path": str(checkpoint.relative_to(base)),
            "size_bytes": resolved.stat().st_size,
            "sha256": actual,
            "sidecar_sha256": expected,
            "training_report_sha256": report_hash,
            "status": statuses,
        })
    return {
        "format": "aethrion-checkpoint-integrity-audit-v1",
        "algorithm": "sha256",
        "read_only": True,
        "checkpoint_count": len(results),
        "verified_count": sum(r["status"] == ["sha256_verified_against_sidecar"] for r in results),
        "issues_count": sum(r["status"] != ["sha256_verified_against_sidecar"] for r in results),
        "checkpoints": results,
        "note": "No sidecar or report is modified. Run against actual downloaded checkpoint bytes, not Git LFS pointer text or repository object IDs.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Directory containing downloaded model artifact folders.")
    parser.add_argument("--output", required=True, help="JSON audit output path.")
    args = parser.parse_args()
    report = audit(args.root)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    temporary.replace(target)
    print(json.dumps({k: report[k] for k in ("checkpoint_count", "verified_count", "issues_count")}))
    return 1 if report["issues_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
