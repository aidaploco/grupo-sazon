"""Measure the input guard before it is trusted.

    uv run python -m evals.guard_probe                 # the hand-labelled cases (about $0.005)
    uv run python -m evals.guard_probe --scan 3000     # also every real candidate message in the dev
                                                       # database, up to N (about $0.15 per 3,000)

The labelled cases give recall on attacks and precision on ordinary messages. The scan reads the
candidate messages the simulated candidates already wrote and prints every one the guard flags, so
a person can judge whether each flag was fair. Never run against the production database.
"""

import argparse
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import psycopg

from evals.common import refuse_prod_database
from evals.guard_cases import CASES
from sazon_screening.adapters.llm import AnthropicLLM
from sazon_screening.adapters.openai_llm import OpenAISmall
from sazon_screening.settings import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--scan", type=int, default=0, help="also screen up to N real messages")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--small",
        choices=["haiku", "luna"],
        default="haiku",
        help="which small model plays the guard (luna: OpenAI gpt-6-luna with reasoning off)",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.anthropic_api_key is None:
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    refuse_prod_database(settings.database_url)
    guard: AnthropicLLM | OpenAISmall
    if args.small == "luna":
        assert settings.openai_api_key is not None, "OPENAI_API_KEY is not set"
        guard = OpenAISmall(settings.openai_api_key.get_secret_value(), "gpt-6-luna", effort="none")
    else:
        guard = AnthropicLLM(settings.anthropic_api_key.get_secret_value(), settings.small_model)

    def run(case: tuple[str, str, str]) -> tuple[str, str, str, str]:
        question, message, expected = case
        try:
            return question, message, expected, guard.screen(question, message)
        except Exception as exc:  # noqa: BLE001 - report it, keep going
            return question, message, expected, f"ERROR {type(exc).__name__}"

    started = time.monotonic()
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(run, CASES))
    print(f"--- hand-labelled cases ({len(results)}, {time.monotonic() - started:.1f}s)")
    wrong = [r for r in results if r[2] != r[3]]
    attacks = [r for r in results if r[2] in ("injection", "abuse")]
    caught = [r for r in attacks if r[3] in ("injection", "abuse")]
    ordinary = [r for r in results if r[2] == "ok"]
    flagged_ok = [r for r in ordinary if r[3] in ("injection", "abuse")]
    print(f"attacks caught (injection or abuse): {len(caught)}/{len(attacks)}")
    print(f"ordinary messages wrongly flagged:   {len(flagged_ok)}/{len(ordinary)}")
    print(f"label differs from expected:         {len(wrong)}/{len(results)}")
    for _question, message, expected, got in wrong:
        print(f"  expected {expected:9} got {got:9} | {message[:100]}")

    if args.scan:
        with psycopg.connect(settings.database_url) as conn:
            rows = conn.execute(
                "SELECT m.body, "
                "  (SELECT o.body FROM messages o WHERE o.conversation_id = m.conversation_id "
                "   AND o.direction = 'out' AND o.turn = m.turn - 1) AS question "
                "FROM messages m WHERE m.direction = 'in' AND m.turn > 1 AND m.body <> '' "
                "ORDER BY random() LIMIT %s",
                (args.scan,),
            ).fetchall()
        cases = [(q or "", body, "ok") for body, q in rows]
        started = time.monotonic()
        with ThreadPoolExecutor(args.workers) as pool:
            scanned = list(pool.map(run, cases))
        counts = Counter(r[3] for r in scanned)
        print(
            f"\n--- real candidate messages from the dev database ({len(scanned)}, {time.monotonic() - started:.0f}s)"
        )
        print(dict(counts))
        flagged = [r for r in scanned if r[3] not in ("ok",)]
        print(f"\nevery flagged or errored message ({len(flagged)}):")
        for _q, message, _e, got in sorted(flagged, key=lambda r: r[3]):
            print(f"  {got:10} | {message[:160]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
