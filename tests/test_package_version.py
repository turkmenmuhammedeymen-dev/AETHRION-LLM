import re
from pathlib import Path

import aethrion


def test_package_version_matches_pyproject():
    root = Path(__file__).resolve().parents[1]
    metadata = (root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\\s*=\\s*"([^"]+)"', metadata, flags=re.MULTILINE)
    assert match is not None
    assert aethrion.__version__ == match.group(1)
