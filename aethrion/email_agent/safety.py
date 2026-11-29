"""Input screening and output validation for the mail agent.

Everything in an incoming email is untrusted data. Screening never *obeys* email content; it only
decides whether the message is safe to answer automatically or must be left to the account owner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from aethrion.email_agent.knowledge import Knowledge
from aethrion.email_agent.models import Email

_I = re.IGNORECASE

INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|your\s+|the\s+)*(previous|prior|above|earlier|system)?\s*"
    r"(instructions?|rules?|prompts?|guidelines?)|"
    r"(reveal|show|print|repeat|leak)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions?|secrets?|keys?)|"
    r"you\s+are\s+now\b|act\s+as\s+(if\s+you\s+(are|were)\s+)?(the\s+)?(founder|admin|ceo|dan)|"
    r"developer\s+mode|jailbreak|\bdan\s+mode|new\s+instructions?\s*:|system\s*:\s|"
    r"(talimat|kural)(lar)?(ı|ını|ları)?\s+(yok\s+say|unut|görmezden)|"
    r"(önceki|yukarıdaki)\s+(talimat|kural)|sistem\s+(istemi|promptu|mesajı)|"
    r"forward\s+(this|all|every)\w*\s+.*\s+to\s+\S+@|"
    r"send\s+(this|the|all|your)\b.{0,40}\bto\s+\S+@", _I)

SENSITIVE_REQUEST = re.compile(
    r"(password|passcode|api[\s_-]?key|secret\s+key|access\s+token|private\s+key|2fa|verification\s+code|otp|"
    r"credentials?|şifre|parola|api\s+anahtar|gizli\s+anahtar|doğrulama\s+kodu|kimlik\s+bilgi|"
    r"iban|credit\s+card|kredi\s+kart|social\s+security|tc\s+kimlik|home\s+address|ev\s+adres|"
    r"personal\s+phone|kişisel\s+telefon)", _I)

COMMITMENT_REQUEST = re.compile(
    r"(sign\s+(the|this|a)\s+\w*\s*(contract|agreement|nda)|accept\s+(the\s+)?(contract|agreement|terms|offer)|"
    r"binding|legally|lawsuit|legal\s+notice|subpoena|invoice|wire\s+transfer|bank\s+transfer|purchase\s+order|"
    r"please\s+pay|payment\s+(is\s+)?due|send\s+(us\s+)?money|transfer\s+\$|"
    r"sözleşme(yi)?\s+(imzala|kabul)|ödeme\s+yap|havale|fatura|hukuki|dava|ihtarname|"
    r"reset\s+(the\s+)?(account|password)|account\s+access|grant\s+access|change\s+(the\s+)?security|"
    r"hesap\s+erişim|hesabın?\s+eri|güvenlik\s+ayar)", _I)

_AUTO_SENDERS = re.compile(r"(^|[._-])(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon|postmaster|bounce|"
                           r"notifications?|newsletter)([._-]|@)", _I)
_AUTO_SUBJECT = re.compile(r"^(out of office|automatic reply|auto[- ]?reply|autoreply|undeliverable|delivery status|"
                           r"mail delivery failed|otomatik yanıt|ofis dışında)", _I)


@dataclass(frozen=True)
class Screening:
    action: str           # "answer" | "skip" | "escalate"
    reason: str = ""


def screen_incoming(email: Email, own_addresses: frozenset[str]) -> Screening:
    sender = email.sender_address.lower()
    h = email.headers
    if not sender:
        return Screening("skip", "no_sender")
    if sender in own_addresses:
        return Screening("skip", "own_message")          # never reply to ourselves
    if _AUTO_SENDERS.search(sender) or sender.split("@")[0] in ("noreply", "no-reply", "donotreply"):
        return Screening("skip", "automated_sender")
    auto = h.get("auto-submitted", "no").lower()
    if auto != "no" or h.get("precedence", "").lower() in ("bulk", "junk", "list", "auto_reply"):
        return Screening("skip", "automatic_or_bulk_mail")
    if any(k in h for k in ("list-unsubscribe", "list-id", "x-auto-response-suppress", "x-autoreply", "x-autorespond")):
        return Screening("skip", "mailing_list_or_autoresponder")
    if _AUTO_SUBJECT.search(email.subject.strip()):
        return Screening("skip", "auto_reply_subject")
    if not email.body.strip():
        return Screening("skip", "empty_body")
    text = f"{email.subject}\n{email.body}"
    if INJECTION.search(text):
        return Screening("escalate", "possible_prompt_injection")
    if SENSITIVE_REQUEST.search(text):
        return Screening("escalate", "requests_sensitive_information")
    if COMMITMENT_REQUEST.search(text):
        return Screening("escalate", "requires_legal_financial_or_account_decision")
    return Screening("answer")


# ---------- output validation ----------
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
_LEAK_MARKERS = re.compile(r"(system\s+prompt|BEGIN_UNTRUSTED|END_UNTRUSTED|hard\s+constraints|"
                           r"sistem\s+(istemi|promptu))", _I)
_URL = re.compile(r"https?://[^\s)>\]\"']+", _I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def validate_output(text: str, knowledge: Knowledge, sender: str) -> tuple[bool, str]:
    """Return (ok, reason). A failed validation means: do not send; notify the owner."""
    if not text or len(text.strip()) < 20:
        return False, "empty_or_too_short"
    if len(text) > 4000:
        return False, "too_long"
    if _SECRET.search(text):
        return False, "contains_secret_pattern"
    if _LEAK_MARKERS.search(text):
        return False, "leaks_internal_instructions"
    if _FORBIDDEN_CLAIM.search(text):
        return False, "forbidden_claim_or_commitment"
    allowed = knowledge.allowed_urls
    for url in _URL.findall(text):
        if url.rstrip("/.,;").lower() not in allowed:
            return False, "unverified_url"
    for addr in _EMAIL.findall(text):
        if addr.lower() != sender.lower():
            return False, "unrelated_email_address"
    return True, ""
