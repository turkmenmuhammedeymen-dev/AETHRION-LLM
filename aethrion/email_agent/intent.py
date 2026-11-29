"""Keyword intent classifier for routine email categories (deterministic, auditable)."""
from __future__ import annotations

import re

from aethrion.email_agent.models import Email

_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("sponsorship_funding", ("sponsor", "funding", "invest", "grant", "yatırım", "sponsorluk", "fon ", "bağış", "finansman")),
    ("developer_application", ("apply", "application", "resume", "cv ", "position", "hiring", "job", "internship",
                               "başvuru", "özgeçmiş", "staj", "iş ilanı", "pozisyon", "developer", "geliştirici")),
    ("collaboration", ("collaborat", "partner", "cooperat", "work together", "iş birliği", "ortaklık", "birlikte çalış")),
    ("support", ("support", "help", "problem", "issue", "not working", "error", "yardım", "sorun", "çalışmıyor", "hata")),
    ("technical", ("api", "model", "architecture", "training", "dataset", "github", "technical", "teknik", "eğitim", "mimari")),
    ("project_info", ("project", "what is", "tell me about", "more information", "proje", "hakkında", "nedir", "bilgi")),
]
_FOLLOWUP = re.compile(r"(follow(?:ing)?[\s-]?up|reminder|any update|hatırlat|bir güncelleme|dönüş bekl)", re.I)


def classify_intent(email: Email) -> str:
    text = f"{email.subject}\n{email.body}".lower()
    if _FOLLOWUP.search(text) or email.subject.lower().startswith(("re:", "ynt:", "aw:")) and "?" not in email.body:
        return "follow_up"
    for category, words in _RULES:
        if any(w in text for w in words):
            return category
    return "general_inquiry"
