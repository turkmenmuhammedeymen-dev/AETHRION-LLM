"""Verified EMSYLLIS knowledge source (configs/email_agent/knowledge.json)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "configs" / "email_agent" / "knowledge.json"


@dataclass(frozen=True)
class Knowledge:
    organization: str
    founder: str
    website: str
    projects: tuple[dict, ...]
    constraints: tuple[str, ...]
    signature: str

    @property
    def allowed_urls(self) -> frozenset[str]:
        urls = {self.website} | {p["url"] for p in self.projects if p.get("url")}
        return frozenset(u.rstrip("/").lower() for u in urls)

    def facts_text(self) -> str:
        lines = [f"Organization: {self.organization} (founder: {self.founder}, site: {self.website})", "Projects:"]
        lines += [f"- {p['name']} ({p.get('url', '')}): {p.get('note', '')}" for p in self.projects]
        lines += ["Hard constraints (never contradict):"] + [f"- {c}" for c in self.constraints]
        return "\n".join(lines)


def load_knowledge(path: str | Path | None = None) -> Knowledge:
    data = json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
    return Knowledge(data["organization"], data["founder"], data["website"], tuple(data["projects"]),
                     tuple(data["constraints"]), data["signature"])
