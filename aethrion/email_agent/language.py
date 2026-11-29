"""Small, dependency-free language detector (tr/en/de/fr/es) for reply language."""
from __future__ import annotations

import re

_WORDS = {
    "tr": "merhaba selam teşekkür ederim lütfen için ile bir bu ve çok nasıl proje başvuru iş birliği "
          "sayın değerli saygılarımla rica ederiz olarak mümkün mü var yok ama daha gibi".split(),
    "en": "hello hi thank thanks please the and for with this that you your we are is would like "
          "regards dear project application collaboration could can about".split(),
    "de": "hallo danke bitte und der die das nicht ich wir sie ist für mit freundliche grüße guten tag "
          "zusammenarbeit bewerbung projekt".split(),
    "fr": "bonjour merci s'il vous plaît et le la les pour avec je nous est cordialement projet "
          "candidature collaboration".split(),
    "es": "hola gracias por favor y el la los para con yo nosotros es saludos cordiales proyecto "
          "solicitud colaboración".split(),
}
_TR_CHARS = set("çğışöüÇĞİŞÖÜ")
_SPECIAL = {"de": set("äöüß"), "fr": set("éèêàçùôî"), "es": set("ñ¿¡áíóú")}


def detect_language(text: str) -> str:
    """Return a language code; falls back to ``en`` when there is no clear signal."""
    tokens = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text.lower())
    if not tokens:
        return "en"
    scores = {lang: sum(1 for t in tokens if t in set(words)) for lang, words in _WORDS.items()}
    if any(ch in _TR_CHARS and ch not in "üÜöÖ" for ch in text) or any(ch in "ışğİŞĞ" for ch in text):
        scores["tr"] += 3
    for lang, chars in _SPECIAL.items():
        scores[lang] += sum(1 for ch in text.lower() if ch in chars) // 2
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "en"
