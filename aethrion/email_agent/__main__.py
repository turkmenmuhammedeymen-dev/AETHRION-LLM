"""CLI: ``python -m aethrion.email_agent [--once] [--dry-run] [--grant]``.

Environment: AETHRION_CONNECT_KEY, AETHRION_CONNECT_DIR, AETHRION_MAIL_USER, AETHRION_MAIL_ADDRESS,
AETHRION_MAIL_OWNER, AETHRION_MAIL_POLL_SECONDS (see docs/EMAIL_AGENT.md).
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
from pathlib import Path

from aethrion.connect import ConnectClient, Permission, build_manager
from aethrion.email_agent.agent import CONNECTOR, PRINCIPAL, AgentConfig, MailAgent
from aethrion.email_agent.engine import engine_from_router
from aethrion.email_agent.store import MailStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="aethrion.email_agent")
    ap.add_argument("--once", action="store_true", help="poll one time and exit")
    ap.add_argument("--dry-run", action="store_true", help="draft replies but never send")
    ap.add_argument("--grant", action="store_true",
                    help="grant the agent read/send/modify on Gmail for AETHRION_MAIL_USER (owner action)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    user = os.environ.get("AETHRION_MAIL_USER", "")
    if not user:
        print("AETHRION_MAIL_USER is required", file=sys.stderr)
        return 2
    manager = build_manager()
    if args.grant:
        manager.permissions.grant(user, PRINCIPAL, CONNECTOR, [Permission.READ, Permission.SEND, Permission.MODIFY])
        print("Granted read/send/modify on gmail to email_agent for", user)
        return 0
    config = AgentConfig.from_env()
    config.dry_run = config.dry_run or args.dry_run
    store = MailStore(Path(os.environ.get("AETHRION_CONNECT_DIR", "connect_data")) / "mail_agent.sqlite")
    agent = MailAgent(ConnectClient(manager, user, PRINCIPAL), engine_from_router(), store, config)
    if not agent.engine.available():
        print("AETHRION chat model is unavailable: the agent will answer nothing (status model_unavailable).",
              file=sys.stderr)
    if args.once:
        for v in agent.run_once():
            print(v.status, v.message_id, v.reason if v.status != "dry_run" else "(draft)")
        return 0
    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    agent.run_forever(float(os.environ.get("AETHRION_MAIL_POLL_SECONDS", "60")), lambda: stop["flag"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
