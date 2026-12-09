"""Chat entry point that delegates to specialists and reads live pages.

Selection only: every specialist call still goes through the router/registry
gates, and an unavailable model is reported honestly (no substitute model).
"""
from __future__ import annotations

import re
from typing import Callable, Iterable

from aethrion.delegation import decide
from aethrion.local_search import LocalSearch
from aethrion.web_fetch import WebFetchError, fetch

_URL = re.compile(r"https?://[^\s)>\]]+")


_CALENDAR = re.compile(r"\b(takvim\w*|etkinlik(ler)?im\w*|toplantı(lar)?ım\w*|ajandam\w*)\b")


def _calendar_answer(connect, note) -> str:
    """Read the user's calendar through CONNECT; permission and connection errors are reported, never hidden."""
    from aethrion.connect.contracts import ConnectorError
    import datetime
    try:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        data = connect.call("google_calendar", "list_events", {"limit": 10, "timeMin": now})
    except ConnectorError as exc:
        note(f"CONNECT hatası: {type(exc).__name__}")
        return ("Takvimine erişemedim: " + str(exc) + " CONNECT sekmesinden Google Calendar'ı bağlayıp "
                "chat için calendar:read iznini verebilirsin.")
    items = data.get("items") or []
    if not items:
        return "Yaklaşan bir takvim etkinliği bulunamadı."
    lines = []
    for item in items[:10]:
        start = (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date") or "?"
        lines.append(f"- {start}: {str(item.get('summary') or '(başlıksız)')[:200]}")
    return "Yaklaşan etkinliklerin (Google Calendar, CONNECT üzerinden):\n" + "\n".join(lines)


def orchestrate(
    message: str,
    available: Iterable[str],
    dispatch: Callable[[str, str], str],
    chat: Callable[[str], str],
    fetch_page: Callable[[str], dict] = fetch,
    trace: list[str] | None = None,
    search: LocalSearch | None = None,
    connect=None,
) -> str:
    """Route one message. If ``trace`` is a list, it receives the real steps taken
    (thinking mode): routing decision, pages read, model availability. It records
    actions only, never invented reasoning."""
    def note(text: str) -> None:
        if trace is not None:
            trace.append(text)

    available = set(available)
    if connect is not None and _CALENDAR.search(message.lower()):
        note("Yönlendirme: CONNECT google_calendar.list_events")
        return _calendar_answer(connect, note)
    plan = decide(message)
    note(f"Yönlendirme: {plan.capability} ({plan.reason})")
    sources: list[dict] = []
    for url in _URL.findall(message)[:2]:
        try:
            sources.append(fetch_page(url))
            note(f"Sayfa okundu: {url}")
        except WebFetchError as exc:
            note(f"Sayfa okunamadı: {url} ({exc})")
            sources.append({"url": url, "title": "", "text": "", "error": str(exc)})
    for s in sources:
        if search is not None and s.get("text"):
            search.add(s["url"], s.get("title", ""), s["text"])
    if search is not None and not sources and plan.needs_web:
        hits = search.search(message)
        note(f"Yerel indekste {len(hits)} sonuç bulundu")
        sources.extend(hits)
    prompt = message
    ok = [s for s in sources if s.get("text")]
    if ok:
        prompt += "\n\nKaynaklar:\n" + "\n".join(f"[{s['url']}] {s['text'][:1500]}" for s in ok)

    if plan.capability != "chat":
        if plan.capability not in available:
            note(f"{plan.capability} modeli yayında değil; başka model kullanılmadı")
            return (f"Bu istek AETHRION-{plan.capability.upper()} modeline yönlendirildi, ancak bu model henüz "
                    "eğitilip yayınlanmadı. Başka bir model yerine geçirilmedi.")
        note(f"{plan.capability} uzman modeline gönderildi")
        result = str(dispatch(plan.capability, prompt))
        if "chat" in available:
            return chat("Uzman model sonucunu kullanıcıya açıkla:\n" + result)
        return result
    if "chat" not in available:
        note("chat modeli yayında değil")
        if ok:
            return "AETHRION sohbet modeli henüz yayınlanmadı. Okunan kaynak:\n" + "\n".join(f"- {s['title'] or s['url']}: {s['url']}" for s in ok)
        return "AETHRION's own trained checkpoint/tokenizer is not loaded. No third-party model is silently substituted."
    note("Yanıt AETHRION sohbet modeliyle üretildi")
    answer = chat(prompt)
    if ok:
        answer += "\n\nKaynaklar: " + ", ".join(s["url"] for s in ok)
    return answer
