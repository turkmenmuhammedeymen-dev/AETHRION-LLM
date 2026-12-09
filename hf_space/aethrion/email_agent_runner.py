"""Run the AETHRION Mail Agent headless:  python -m aethrion.email_agent_runner [--once | --status]

Required environment
  AETHRION_EMAIL_AGENT_USER            CONNECT user id that owns the mailbox connection (the Space login user)
  AETHRION_EMAIL_AGENT_OWN_ADDRESSES   comma separated mailbox addresses (loop prevention)
Optional
  AETHRION_EMAIL_AGENT_OWNER           where "needs your decision" notices go
  AETHRION_EMAIL_AGENT_POLL_SECONDS    polling interval (default 60)
  AETHRION_EMAIL_AGENT_PROVIDER        gmail (default)
plus the usual CONNECT variables (credential key, OAuth client). Nothing is sent unless the native CHAT model
is ready and the user has granted mailbox:read, mailbox:send and mailbox:modify to actor ``email_agent``.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time

from aethrion.connect import ConnectorPrincipal, Operation, build_connect_service
from aethrion.email_agent import AETHRIONModelUnavailable, EmailAgent
from aethrion.email_poller import EmailPoller

NEEDED_GRANTS = (("read", "mailbox:read"), ("send", "mailbox:send"), ("modify", "mailbox:modify"))


def native_chat_generator():
    """Return generate(prompt) backed by the native CHAT model, or raise AETHRIONModelUnavailable."""
    try:
        from aethrion.api import build_router
        router, providers = build_router(allow_remote_providers=False, allow_local_model=True)
    except Exception as exc:  # noqa: BLE001 - heavy dependencies or missing release manifest
        raise AETHRIONModelUnavailable("native runtime could not start: " + type(exc).__name__) from exc
    runtime = providers.get("runtime")
    if runtime is None or "chat" not in router.available():
        raise AETHRIONModelUnavailable("CHAT and SAFE are not both ready.")

    def generate(prompt: str) -> str:
        result = runtime.generate_text("chat", prompt, max_new_tokens=512, temperature=0.35, top_k=40, top_p=0.9)
        text = result.get("text") if isinstance(result, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise AETHRIONModelUnavailable("Native CHAT returned no text.")
        return text

    return generate


def build_agent(env=os.environ) -> tuple[EmailAgent, EmailPoller]:
    user = env.get("AETHRION_EMAIL_AGENT_USER", "").strip()
    own = [a.strip() for a in env.get("AETHRION_EMAIL_AGENT_OWN_ADDRESSES", "").split(",") if a.strip()]
    if not user or not own:
        raise SystemExit("AETHRION_EMAIL_AGENT_USER and AETHRION_EMAIL_AGENT_OWN_ADDRESSES are required")

    state = {"fn": None, "next": 0.0}

    def lazy_generate(prompt: str) -> str:
        """Load the native CHAT model on first use; while it is unavailable retry at most every 5 minutes."""
        if state["fn"] is None:
            if time.time() < state["next"]:
                raise AETHRIONModelUnavailable("native CHAT is not ready (will retry)")
            try:
                state["fn"] = native_chat_generator()
            except AETHRIONModelUnavailable:
                state["next"] = time.time() + 300.0
                raise
        return state["fn"](prompt)

    agent = EmailAgent(connect=build_connect_service(), principal=ConnectorPrincipal(user, actor_id="email_agent"),
                       generate_with_aethrion=lazy_generate, own_addresses=own,
                       provider=env.get("AETHRION_EMAIL_AGENT_PROVIDER", "gmail"))
    return agent, EmailPoller(agent, owner_address=env.get("AETHRION_EMAIL_AGENT_OWNER", ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="aethrion.email_agent_runner")
    ap.add_argument("--once", action="store_true", help="poll once and exit")
    ap.add_argument("--status", action="store_true", help="show readiness (model, grants) and exit; sends nothing")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    agent, poller = build_agent()
    if args.status:
        try:
            native_chat_generator()
            model = "ready"
        except AETHRIONModelUnavailable as exc:
            model = f"unavailable ({exc})"
        print("native CHAT:", model)
        for op, scope in NEEDED_GRANTS:
            granted = agent.connect.has_permission(agent.principal, agent.provider, Operation(op), scope)
            print(f"grant {op} {scope}:", "yes" if granted else "MISSING")
        return 0
    print("Messages are answered only when native CHAT (with SAFE) is ready; otherwise they stay unread.", file=sys.stderr)
    if args.once:
        for r in poller.poll_once():
            print(r.status, r.message_id, r.reason)
        return 0
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    poller.run_forever(float(os.environ.get("AETHRION_EMAIL_AGENT_POLL_SECONDS", "60")), lambda: stop["flag"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
