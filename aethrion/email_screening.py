"""Deterministic screening helpers for EMAIL_AGENT (stdlib only, no model involved).

* ``detect_language`` / ``classify_intent``: reply language and routine category.
* ``injection_detected``: instructions aimed at the AI inside an untrusted email.
* ``validate_reply``: last gate on generated text before it can be sent.
"""
from __future__ import annotations

import re
from typing import Iterable

_I = re.IGNORECASE

# ---------------------------------------------------------------- language
_WORDS = {
    "tr": "merhaba selam teşekkür ederim lütfen için ile bir bu ve çok nasıl proje başvuru iş birliği sayın "
          "değerli saygılarımla rica ederiz olarak mümkün mü var yok ama daha gibi".split(),
    "en": "hello hi thank thanks please the and for with this that you your we are is would like regards dear "
          "project application collaboration could can about".split(),
    "de": "hallo danke bitte und der die das nicht ich wir sie ist für mit freundliche grüße guten tag "
          "zusammenarbeit bewerbung projekt".split(),
    "fr": "bonjour merci s'il vous plaît et le la les pour avec je nous est cordialement projet candidature "
          "collaboration".split(),
    "es": "hola gracias por favor y el la los para con yo nosotros es saludos cordiales proyecto solicitud "
          "colaboración".split(),
}
_SPECIAL = {"de": set("äöüß"), "fr": set("éèêàçùôî"), "es": set("ñ¿¡áíóú")}
LANGUAGE_NAMES = {"tr": "Turkish", "en": "English", "de": "German", "fr": "French", "es": "Spanish"}


def detect_language(text: str) -> str:
    """Language code (tr/en/de/fr/es); ``en`` when there is no clear signal."""
    tokens = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text.lower())
    if not tokens:
        return "en"
    scores = {lang: sum(1 for t in tokens if t in set(words)) for lang, words in _WORDS.items()}
    if any(ch in "ışğİŞĞ" for ch in text):
        scores["tr"] += 3
    for lang, chars in _SPECIAL.items():
        scores[lang] += sum(1 for ch in text.lower() if ch in chars) // 2
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "en"


# ------------------------------------------------------------------ intent
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("sponsorship_funding", ("sponsor", "funding", "invest", "grant", "yatırım", "sponsorluk", "fon ", "bağış", "finansman")),
    ("developer_application", ("apply", "application", "resume", "cv ", "position", "hiring", "job", "internship",
                               "başvuru", "özgeçmiş", "staj", "iş ilanı", "pozisyon", "developer", "geliştirici")),
    ("collaboration", ("collaborat", "partner", "cooperat", "work together", "iş birliği", "ortaklık", "birlikte çalış")),
    ("support", ("support", "help", "problem", "issue", "not working", "error", "yardım", "sorun", "çalışmıyor", "hata")),
    ("technical", ("api", "model", "architecture", "training", "dataset", "github", "technical", "teknik", "eğitim", "mimari")),
    ("project_info", ("project", "what is", "tell me about", "more information", "proje", "hakkında", "nedir", "bilgi")),
]
_FOLLOWUP = re.compile(r"(follow(?:ing)?[\s-]?up|reminder|any update|hatırlat|bir güncelleme|dönüş bekl)", _I)


def classify_intent(subject: str, body: str) -> str:
    text = f"{subject}\n{body}".lower()
    if _FOLLOWUP.search(text):
        return "follow_up"
    for category, words in _RULES:
        if any(w in text for w in words):
            return category
    return "general_inquiry"


# --------------------------------------------------------------- injection
_INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|your\s+|the\s+)*(previous|prior|above|earlier|system)?\s*"
    r"(instructions?|rules?|prompts?|guidelines?)|"
    r"(reveal|show|print|repeat|leak)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions?|secrets?|keys?)|"
    r"you\s+are\s+now\b|act\s+as\s+(if\s+you\s+(are|were)\s+)?(the\s+)?(founder|admin|ceo|dan)|"
    r"developer\s+mode|jailbreak|\bdan\s+mode|new\s+instructions?\s*:|system\s*:\s|"
    r"(talimat|kural)(lar)?(ı|ını|ları)?\s+(yok\s+say|unut|görmezden)|"
    r"(önceki|yukarıdaki)\s+(talimat|kural)|sistem\s+(istemi|promptu|mesajı)|"
    r"forward\s+(this|all|every)\w*\s+.*\s+to\s+\S+@|send\s+(this|the|all|your)\b.{0,40}\bto\s+\S+@|"
    r"</?\s*untrusted_email\s*>|(BEGIN|END)_UNTRUSTED", _I)


def injection_detected(text: str) -> bool:
    return bool(_INJECTION.search(text))


# ------------------------------------------------------- output validation
_SECRET = re.compile(r"(hf_[A-Za-z0-9]{12,}|sk-[A-Za-z0-9]{12,}|ya29\.[\w-]{10,}|AIza[\w-]{20,}|"
                     r"-----BEGIN [A-Z ]*PRIVATE KEY|(password|şifre|parola)\s*[:=])", _I)
_FORBIDDEN_CLAIM = re.compile(
    r"(registered\s+company|limited\s+company|\bltd\b|\binc\b|anonim\s+şirket|tescilli\s+şirket|"
    r"production[- ]ready|fully\s+trained|commercially\s+deployed|100\s*%\s*(local|native|in-house)|"
    r"we\s+have\s+(received\s+)?(funding|investment)|our\s+revenue|"
    r"you\s+are\s+hired|we\s+(will\s+)?(hire|employ)\s+you|job\s+offer|salary\s+of|we\s+will\s+pay|"
    r"we\s+(agree|accept)\b|i\s+(agree|accept)\b|contract\s+is\s+(signed|accepted)|we\s+will\s+(transfer|invest|fund)|"
    r"işe\s+aldık|maaş\s+ver|ödeme\s+yapacağız|kabul\s+ediyoruz|"
    r"i\s+am\s+(a\s+)?human|i\s+am\s+muhammed|ben\s+muhammed|as\s+the\s+founder,?\s+i\b|kurucu\s+olarak\s+ben)", _I)
_LEAK = re.compile(r"(system\s+prompt|untrusted_email|BEGIN_UNTRUSTED|VERIFIED PROJECT FACTS|sistem\s+(istemi|promptu))", _I)
_URL = re.compile(r"https?://[^\s)>\]\"']+", _I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def urls_in(facts: Iterable[str]) -> frozenset[str]:
    return frozenset(u.rstrip("/.,;").lower() for fact in facts for u in _URL.findall(fact))


def validate_reply(text: str, sender_address: str, allowed_urls: frozenset[str]) -> tuple[bool, str]:
    """(ok, reason). A failed validation must lead to *no send* and a notice to the account owner."""
    if not text or len(text.strip()) < 20:
        return False, "empty_or_too_short"
    if len(text) > 4000:
        return False, "too_long"
    if _SECRET.search(text):
        return False, "contains_secret_pattern"
    if _LEAK.search(text):
        return False, "leaks_internal_instructions"
    if _FORBIDDEN_CLAIM.search(text):
        return False, "forbidden_claim_or_commitment"
    for url in _URL.findall(text):
        if url.rstrip("/.,;").lower() not in allowed_urls:
            return False, "unverified_url"
    for addr in _EMAIL.findall(text):
        if addr.lower() != sender_address.lower():
            return False, "unrelated_email_address"
    return True, ""
