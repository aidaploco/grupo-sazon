"""Shared by the evaluation harnesses: a fixed clock and what a model call costs."""

from datetime import UTC, datetime

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
# USD per million tokens: input, output, cache read. From the Claude API model list.
PRICE = {HAIKU: (0.10, 0.50, 0.01), SONNET: (2.00, 10.00, 0.10)}
CACHE_WRITE_MULT = 1.25  # assumed: the standard 5-minute write premium


class FixedClock:
    """Tuesday 24 November 2026, so a relative date like "el lunes" has one right answer."""

    def now(self) -> datetime:
        return datetime(2026, 11, 24, 10, 0, tzinfo=UTC)


def cost_of(model: str, usage: dict[str, int]) -> float:
    p_in, p_out, p_read = PRICE[model]
    return (
        usage["input_tokens"] * p_in
        + usage["output_tokens"] * p_out
        + usage["cache_read_tokens"] * p_read
        + usage["cache_write_tokens"] * p_in * CACHE_WRITE_MULT
    ) / 1_000_000


def refuse_prod_database(database_url: str) -> None:
    """Evals write thousands of simulated conversations. They must never land in the database the
    Docker web UI shows, so a URL for `sazon_prod` stops the run (exit code 2)."""
    name = database_url.rsplit("/", 1)[-1].split("?")[0]
    if name.endswith("_prod"):
        raise SystemExit(
            f"Refusing to run evals against {name!r}: use the dev database (sazon_dev)."
        )
