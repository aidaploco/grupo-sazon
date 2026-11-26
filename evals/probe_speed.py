"""Speed probe: where does a tool-loop message spend its time, and which settings are fastest?

    DATABASE_URL=... uv run python -m evals.probe_speed

Runs the real loop (same prompts, tools and rules) on Sonnet 5.5 for a one-fact and a three-fact
message under each effort and thinking setting, one conversation at a time so concurrency does
not blur the timings. Records rounds, seconds, tokens, and whether the right answers got saved.
"""

import random
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass

from evals.common import SONNET, FixedClock, cost_of, refuse_prod_database
from sazon_screening.adapters.anthropic_llm import AnthropicLLM
from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.core.models import Field
from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.turn import Deps, begin, handle_turn
from sazon_screening.settings import get_settings

REPS = 3
CAP_USD = 0.60

MESSAGES = {
    "1 fact": (
        "Sí, tengo carnet de conducir",
        {Field.LICENCE: True},
    ),
    "3 facts": (
        "Sí tengo carnet, vivo en CDMX y puedo trabajar tiempo completo",
        {Field.LICENCE: True, Field.CITY: "Ciudad de México", Field.AVAILABILITY: ["full_time"]},
    ),
}
# (effort, thinking label, thinking parameter). On Sonnet 5.5 thinking cannot be disabled;
# "between_tools" is the lighter mode and is accepted only at effort high or below.
VARIANTS = [
    ("low", "adaptive", None),
    ("low", "between_tools", {"type": "between_tools"}),
    ("medium", "adaptive", None),
    ("medium", "between_tools", {"type": "between_tools"}),
    ("high", "adaptive", None),
    ("high", "between_tools", {"type": "between_tools"}),
]


@dataclass
class Sample:
    seconds: float
    calls: int
    output_tokens: int
    tools: int
    correct: bool
    source: str
    cost: float


def main() -> int:
    settings = get_settings()
    if settings.anthropic_api_key is None:
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    key = settings.anthropic_api_key.get_secret_value()
    refuse_prod_database(settings.database_url)
    migrate(settings.database_url)
    store = PgStore(settings.database_url)
    jobs = [(v, m, r) for v in VARIANTS for m in MESSAGES for r in range(REPS)]
    random.Random(11).shuffle(jobs)  # interleaved, so drift over time hits every variant equally
    samples: dict[tuple[str, str, str], list[Sample]] = defaultdict(list)
    spent = 0.0
    try:
        for n, ((effort, label, thinking), message, _rep) in enumerate(jobs, 1):
            if spent > CAP_USD:
                print(f"stopping: spend ${spent:.2f} passed the cap", file=sys.stderr)
                break
            llm = AnthropicLLM(
                key,
                SONNET,
                timeout=30.0,
                max_retries=0,
                effort=effort,
                cache=True,
                thinking=thinking,
            )
            deps = Deps(
                store,
                llm,
                FixedClock(),
                tool_llm=llm,
                loop_options=LoopOptions(cache_friendly=True, early_stop=True),
            )
            cid = store.create_conversation(channel="probe", market="es").id
            begin(deps, cid)
            handle_turn(
                deps, cid, "sí", f"{cid}-1", "probe"
            )  # consent: judged in code, no model call
            text, expected = MESSAGES[message]
            started = time.monotonic()
            result = handle_turn(deps, cid, text, f"{cid}-2", "probe")
            seconds = time.monotonic() - started
            stored = {f: v.value for f, v in store.get_conversation(cid).fields.items()}
            stats = result.stats or {}
            sample = Sample(
                seconds=seconds,
                calls=int(stats.get("model_calls", 0)),
                output_tokens=int(stats.get("output_tokens", 0)),
                tools=len(stats.get("tool_calls", [])),
                correct=all(stored.get(f) == v for f, v in expected.items()),
                source=str(stats.get("reply_source")),
                cost=cost_of(SONNET, llm.usage),
            )
            spent += sample.cost
            samples[(effort, label, message)].append(sample)
            print(
                f"{n:2d}/{len(jobs)} effort={effort:6} thinking={label:13} {message:8} "
                f"{seconds:5.1f}s calls={sample.calls} tools={sample.tools} "
                f"ok={sample.correct} ${sample.cost:.4f}",
                flush=True,
            )
    finally:
        store.close()

    print(f"\nSpent ${spent:.2f}. Median over {REPS} runs (min-max):\n")
    print(
        f"{'effort':7} {'thinking':14} {'message':8} {'seconds':>16} {'rounds':>6} {'out tok':>8} {'tools':>5} {'right':>6} {'$/msg':>7}"
    )
    for (effort, label, message), rows in sorted(
        samples.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1])
    ):
        secs = sorted(r.seconds for r in rows)
        print(
            f"{effort:7} {label:14} {message:8} "
            f"{statistics.median(secs):5.1f} ({secs[0]:.1f}-{secs[-1]:.1f})".ljust(48)
            + f"{statistics.median(r.calls for r in rows):6.0f} "
            f"{statistics.median(r.output_tokens for r in rows):8.0f} "
            f"{statistics.median(r.tools for r in rows):5.0f} "
            f"{sum(r.correct for r in rows):3d}/{len(rows)} "
            f"{statistics.mean(r.cost for r in rows):7.4f}"
        )
    per_round = [r.seconds / r.calls for rows in samples.values() for r in rows if r.calls]
    if per_round:
        print(
            f"\nSeconds per model round, across everything: median {statistics.median(per_round):.1f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
