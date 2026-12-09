"""Paket kataloğunu Space arayüzünde göstermek için yardımcılar (ödeme kodu içermez)."""
from __future__ import annotations

import json
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_PLAN_CANDIDATES = (_HERE.parent / "plans" / "plans.json", _HERE.parent / "plans.json")
_MANIFEST_CANDIDATES = (_HERE.parent / "models" / "manifest.json",)
LOGIN_URL = "https://www.aethrion.dev"


def _read_json(candidates):
    for path in candidates:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def load_plans() -> dict | None:
    return _read_json(_PLAN_CANDIDATES)


def released_models() -> set[str]:
    manifest = _read_json(_MANIFEST_CANDIDATES) or {}
    return {k for k, v in (manifest.get("models") or {}).items() if isinstance(v, dict) and v.get("status") == "released"}


def render_packages(plans: dict | None, released: set[str], username: str | None) -> str:
    if not plans or not plans.get("plans"):
        return "Paket bilgisi şu an yüklenemedi."
    lines = ["## Paketler", ""]
    if username:
        lines.append(f"Hesabın: **{username}**. Yükseltmek için bir paket seç.")
    else:
        lines.append(f"Bir paket seçmek için önce giriş yapmalısın: [{LOGIN_URL}]({LOGIN_URL})")
    lines.append("")
    for plan in plans["plans"]:
        badge = " · **En popüler**" if plan.get("popular") else ""
        lines.append(f"### {plan.get('label')} — {plan.get('price_label') or 'Fiyat yakında'}{badge}")
        for item in plan.get("highlights") or []:
            lines.append(f"- {item}")
        models = plan.get("models") or []
        active = [m for m in models if m in released]
        pending = [m for m in models if m not in released]
        lines.append(f"- Şu an açık modeller: {', '.join(active) if active else 'henüz yok (modeller yayınlandıkça açılır)'}")
        if pending:
            lines.append(f"- Yayın bekleyen: {', '.join(pending)}")
        lines.append("")
    lines.append("_Ödeme, sağlayıcının güvenli sayfasında yapılır; kart bilgisi saklanmaz. Hiçbir model, değerlendirme kapıları geçilmeden açılmaz._")
    return "\n".join(lines)


def choose_plan(plan_id: str | None, username: str | None) -> str:
    if not plan_id:
        return "Bir paket seç."
    if not username:
        return f"Önce giriş yapmalısın: {LOGIN_URL}"
    return "Ödeme sistemi bu uygulamada henüz etkin değil. Etkinleştiğinde buradan satın alabileceksin."
