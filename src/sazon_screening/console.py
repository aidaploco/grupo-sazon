"""Talk to the agent in a terminal: `python -m sazon_screening.console`.

Runs against the real model and the real database, so it needs DATABASE_URL and
ANTHROPIC_API_KEY (see .env.example). Use made-up details, not a real person's.
"""

import argparse
import sys
import uuid

from sazon_screening.adapters.channels.console import ConsoleChannel
from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.summary import build_summary
from sazon_screening.core.turn import begin, handle_turn
from sazon_screening.settings import get_settings, missing_keys
from sazon_screening.wiring import build_agent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chat with the screening agent.")
    parser.add_argument("--market", choices=["es", "mx"], default="es")
    parser.add_argument(
        "--lang", choices=["es", "en"], default="es", help="language of the opening"
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    if missing := missing_keys(settings):
        print(f"{', '.join(missing)} not set (see .env.example).", file=sys.stderr)
        return 2

    migrate(settings.database_url)
    store = PgStore(settings.database_url)
    deps = build_agent(settings, store).deps
    channel = ConsoleChannel()
    try:
        conversation_id = store.create_conversation(
            channel="console", market=args.market, language=args.lang
        ).id
        opening = begin(deps, conversation_id)
        if opening.reply:
            channel.send(conversation_id, opening.reply)
        run = uuid.uuid4().hex[:8]
        turn = 0
        while store.get_conversation(conversation_id).state not in TERMINAL:
            try:
                text = input("Tú: " if args.lang == "es" else "You: ")
            except (EOFError, KeyboardInterrupt):
                print("\n(conversación sin terminar)")
                return 0
            turn += 1
            result = handle_turn(deps, conversation_id, text, f"console-{run}-{turn}")
            if result.reply:
                channel.send(conversation_id, result.reply)
        record = store.get_conversation(conversation_id)
        print("--- resumen para el reclutador ---")
        print(build_summary(record).text())
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
