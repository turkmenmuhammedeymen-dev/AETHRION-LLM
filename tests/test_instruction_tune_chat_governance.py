import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ci.instruction_tune_chat import apply_chat_governance  # noqa: E402


def test_chat_governance_never_opens_training_without_safety_review(tmp_path):
    import pytest
    from aethrion.data_governance import GovernanceError

    manifest = tmp_path / "chat.json"
    original = {"training_allowed": False, "owner_approval": False,
                "sources": [{"allow_training": False, "privacy_reviewed": False}]}
    manifest.write_text(json.dumps(original))
    governance = json.loads((ROOT / "data/authored/chat/GOVERNANCE.json").read_text(encoding="utf-8"))

    if governance.get("safety_reviewed") is not True:
        with pytest.raises(GovernanceError, match="human governance approval is not approved"):
            apply_chat_governance(manifest, governance)
        assert json.loads(manifest.read_text()) == original
    else:
        apply_chat_governance(manifest, governance)
        out = json.loads(manifest.read_text())
        assert out["training_allowed"] and out["owner_approval"]
        assert out["governance"]["model_id"] == "chat"
        assert out["sources"][0]["allow_training"]
        assert out["sources"][0]["evidence_uri"] == governance["evidence_uri"]


def test_unapproved_governance_is_refused(tmp_path):
    import pytest
    from aethrion.data_governance import GovernanceError
    manifest = tmp_path / "chat.json"
    manifest.write_text("{}")
    with pytest.raises(GovernanceError):
        apply_chat_governance(manifest, {"schema": "aethrion-human-review-v1", "model_id": "chat",
                                         "approval_status": "pending"})
    assert manifest.read_text() == "{}"
