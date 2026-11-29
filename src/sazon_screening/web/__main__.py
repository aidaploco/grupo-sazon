"""Run the API: `python -m sazon_screening.web`. Needs DATABASE_URL and ANTHROPIC_API_KEY."""

import argparse
import sys

import uvicorn

from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.settings import get_settings, missing_keys
from sazon_screening.web.app import create_app
from sazon_screening.wiring import build_agent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the JSON API for the frontend.")
    # Localhost by default: the recruiter endpoints have no login and show candidates' words.
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    settings = get_settings()
    if missing := missing_keys(settings):
        print(f"{', '.join(missing)} not set (see .env.example).", file=sys.stderr)
        return 2
    migrate(settings.database_url)
    store = PgStore(settings.database_url)
    app = create_app(build_agent(settings, store).deps, store, settings)
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level=settings.log_level.lower())
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
