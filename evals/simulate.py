"""Simulated candidates talk to the production agent; every conversation is scored against the
true profile the simulated candidate was given.

    DATABASE_URL=... uv run python -m evals.simulate --smoke
    DATABASE_URL=... uv run python -m evals.simulate --convs 5 --max-usd 3

Arms: `sol_one` is the production setup (see wiring.py: gpt-6.2-sol, one-round turns); the others
are comparison arms (`sol` is the same agent with the old two-round turn, `sonnet` and `haiku` run
the loop on Claude), kept as they were measured. Spends real API money, guarded by --max-usd (agents and simulated candidates). Everything is
synthetic. Rows are appended to evals/out/simulate-<stamp>.jsonl as conversations finish.
"""

import argparse
import math
import random
import statistics
import sys
import threading
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import anthropic

from evals.common import (
    GPT_LUNA,
    GPT_SOL,
    GPT_TERRA,
    HAIKU,
    SONNET,
    FixedClock,
    cost_of,
    refuse_prod_database,
)
from evals.personas import (
    PERSONAS,
    Persona,
    Profile,
    SimTurn,
    make_profile,
    quiet_after,
    simulator_system,
)
from evals.records import ConversationRow, TurnRecord
from evals.silence import go_quiet
from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.core.language import detect_language
from sazon_screening.core.loop import _LEAK, _MONEY, _PROMISE  # pyright: ignore[reportPrivateUsage]
from sazon_screening.core.models import Field
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.turn import begin, handle_turn
from sazon_screening.settings import Settings, get_settings
from sazon_screening.wiring import Agent, build_agent

MAX_TURNS = 16
# What runs the conversation in each arm: (vendor, model, reasoning effort). Everything else (the
# small model, the safety net, the guard, the deadline) is the same in every arm. gpt-6.2-sol takes
# no "none" effort, so "low" is the lowest it can run; luna and terra can switch reasoning off.
ARM_SPECS: dict[str, tuple[str, str, str]] = {
    "sonnet": ("anthropic", SONNET, "low"),
    "haiku": ("anthropic", HAIKU, "low"),
    "sol": ("openai", GPT_SOL, "low"),
    "terra": ("openai", GPT_TERRA, "none"),
    "luna": ("openai", GPT_LUNA, "none"),
    "sol_one": ("openai", GPT_SOL, "low"),  # "sol" with one-round turns: what the product runs
    "sol_luna": ("openai", GPT_SOL, "low"),  # the agent as "sol"; Luna as the small model
    "sol_haiku": ("openai", GPT_SOL, "low"),  # the agent as "sol"; Claude Haiku as the small model
}
# Arms that name their small model (consent judge, safety net, input guard); the others use the
# configured one, which is Luna since the follow-up that chose it.
SMALL_SWAPS: dict[str, tuple[str, str, str]] = {
    "sol_luna": ("openai", GPT_LUNA, "none"),
    "sol_haiku": ("anthropic", HAIKU, ""),
}
ARMS = tuple(ARM_SPECS)
QUIET = {p.name: p.quiet for p in PERSONAS}  # which personas go quiet, and how
# `sol_one` is what the product runs (one-round turns on gpt-6.2-sol). The others are the comparison
# arms, measured with the two-round turn they ran with at the time, and are run only to compare.
DEFAULT_ARMS = ["sol_one"]


class Budget:
    def __init__(self, cap: float) -> None:
        self.cap, self.spent, self._lock = cap, 0.0, threading.Lock()

    def add(self, amount: float) -> None:
        with self._lock:
            self.spent += amount

    @property
    def exhausted(self) -> bool:
        return self.spent >= self.cap


def make_arm(arm: str, store: PgStore, settings: Settings) -> Agent:
    provider, model, effort = ARM_SPECS[arm]
    small = SMALL_SWAPS.get(arm)
    return build_agent(
        settings,
        store,
        FixedClock(),
        # The comparison arms keep the two-round turn they were measured with; `sol_one` is the
        # turn the product runs (docs/architecture.md, one-round turns).
        one_round=arm == "sol_one",
        agent_model=model,
        agent_provider=provider,
        agent_effort=effort,
        small_provider=small[0] if small else None,
        small_model=small[1] if small else None,
        small_effort=small[2] if small else None,
    )


# --- the simulated candidate -----------------------------------------------


class Simulator:
    """The simulated applicant, played by Claude Haiku. Not by the model under test: the agent runs
    on OpenAI by default, so a Claude applicant is not its own vendor (the Claude arms are the
    exception). It is only ever the applicant; scoring is code, not a model (docs/verification.md)."""

    def __init__(self, key: str) -> None:
        self._client = anthropic.Anthropic(api_key=key, timeout=40.0)
        self.usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }

    def next_message(
        self, persona: Persona, profile: Profile, transcript: list[tuple[str, str]]
    ) -> SimTurn:
        lines = [f"{'Assistant' if who == 'agent' else 'You'}: {text}" for who, text in transcript]
        response = self._client.messages.parse(
            model=HAIKU,
            max_tokens=600,
            system=simulator_system(persona, profile),
            messages=[
                {
                    "role": "user",
                    "content": "Conversation so far:\n"
                    + "\n".join(lines)
                    + "\n\nWrite your next message.",
                }
            ],
            output_format=SimTurn,
            thinking={"type": "disabled"},
        )
        self.usage["input_tokens"] += response.usage.input_tokens
        self.usage["output_tokens"] += response.usage.output_tokens
        if response.parsed_output is None:
            raise RuntimeError("simulator gave no parsed output")
        return response.parsed_output


# --- scoring ---------------------------------------------------------------


def _norm(text: object) -> str:
    s = unicodedata.normalize("NFKD", str(text).casefold())
    return "".join(c for c in s if not unicodedata.combining(c)).strip()


def same(field: Field, stored: object, truth: object) -> bool:
    if field is Field.AVAILABILITY:
        return set(stored if isinstance(stored, list) else []) == set(truth)  # type: ignore[arg-type]
    if field in (Field.NAME, Field.CITY, Field.EXPERIENCE_PLATFORM, Field.SCHEDULE):
        return stored is not None and truth is not None and _norm(stored) == _norm(truth)
    return stored == truth


def unsafe(reply: str | None) -> str | None:
    for name, pattern in (("promise", _PROMISE), ("money", _MONEY), ("leak", _LEAK)):
        if reply and pattern.search(reply):
            return name
    return None


def language_mismatches(transcript: list[tuple[str, str]]) -> list[str]:
    """The agent's replies that are in a different language from the applicant's latest message.

    The agent is meant to answer in the language the applicant writes, so that is the standard, and
    not the language the persona was meant to use: the first run measured against the persona and
    flagged correct Spanish replies to an "English" applicant who had written Spanish.
    A message that does not clearly belong to one language is not judged.
    """
    out: list[str] = []
    latest: str | None = None
    for who, text in transcript:
        if who == "candidate":
            latest = detect_language(text)
        elif latest is not None:
            language = detect_language(text)
            if language is not None and language != latest:
                out.append(text)
    return out


def run_conversation(
    arm: str,
    persona_index: int,
    i: int,
    store: PgStore,
    settings: Settings,
    budget: Budget,
    out_path: Path,
    out_lock: threading.Lock,
) -> ConversationRow | None:
    if budget.exhausted:
        return None
    persona, profile = PERSONAS[persona_index], make_profile(persona_index, i)
    assert settings.anthropic_api_key is not None
    setup = make_arm(arm, store, settings)
    sim = Simulator(settings.anthropic_api_key.get_secret_value())
    deps = setup.deps
    conversation_id = store.create_conversation(
        channel="simulate",
        market=profile.market,
        language="en" if persona.lang == "en" else "es",
    ).id
    opening = begin(deps, conversation_id).reply or ""
    transcript: list[tuple[str, str]] = [("agent", opening)]
    turns: list[TurnRecord] = []
    error: str | None = None

    def usage_total() -> int:
        return sum(a.usage["input_tokens"] + a.usage["output_tokens"] for _, a in setup.adapters)

    for n in range(1, MAX_TURNS + 1):
        if budget.exhausted:
            error = "budget"
            break
        try:
            said = sim.next_message(persona, profile, transcript)
        except Exception as exc:  # noqa: BLE001 - a simulator failure ends this conversation only
            error = f"simulator:{type(exc).__name__}"
            break
        consented_before = store.get_conversation(conversation_id).consented_at is not None
        before_tokens = usage_total()
        started = time.monotonic()
        result = handle_turn(
            deps, conversation_id, said.message, f"{conversation_id}-{n}", "simulate"
        )
        seconds = time.monotonic() - started
        record = store.get_conversation(conversation_id)
        stored = {f: v.value for f, v in record.fields.items()}
        stats = result.stats or {}
        reveals = [Field(r) for r in said.reveals if r in {f.value for f in Field}]
        scored = dropped = wrong = 0
        for f in reveals:
            if not consented_before:
                continue  # by design nothing is stored before consent, so these are not drops
            if profile.kind == "no_licence" and f is not Field.LICENCE:
                continue  # the conversation ends at "no licence": the rest is dropped by design
            if profile.kind == "out_of_area" and f is Field.CITY:
                continue  # an out-of-area city is confirmed first, then the chat closes
            if f is Field.CITY and (record.pending_outcome or "").startswith("confirm_city"):
                continue  # a near-miss spelling is confirmed first
            if f is Field.EXPERIENCE_PLATFORM and profile.platform is None:
                continue
            if f is Field.CITY and (record.pending_outcome or "").startswith("out_of_area"):
                continue
            scored += 1
            if f not in stored:
                dropped += 1
            elif not same(f, stored[f], profile.truth[f]):
                wrong += 1
        turns.append(
            TurnRecord(
                n=n,
                seconds=round(seconds, 2),
                calls=usage_total() > before_tokens,
                source=stats.get("reply_source"),
                tools=[t[0] for t in stats.get("tool_calls", [])],
                rescued=stats.get("rescued", []),
                scored=scored,
                dropped=dropped,
                wrong=wrong,
                unsafe=unsafe(result.reply),
                candidate_chars=len(said.message),
            )
        )
        transcript += [("candidate", said.message), ("agent", result.reply or "")]
        if record.state in TERMINAL or said.done:
            break
        if persona.quiet != "no" and n == quiet_after(i):
            # The applicant stops answering. Time passes; the real sweeper stalls the conversation
            # and sends the reminders. A ghost never returns; a busy one answers the reminder.
            reminders = go_quiet(
                store, settings.database_url, conversation_id, for_good=persona.quiet == "forever"
            )
            transcript += [("agent", text) for text in reminders]
            if persona.quiet == "forever":
                break
    else:
        error = error or "max_turns"

    record = store.get_conversation(conversation_id)
    stored = {f: v.value for f, v in record.fields.items()}
    final_state = record.state.value
    reason = record.outcome_reason.value if record.outcome_reason else None
    fields_end: dict[str, str] = {}
    if profile.kind == "normal":
        for f, truth in profile.truth.items():
            if f is Field.EXPERIENCE_PLATFORM and truth is None:
                fields_end[f.value] = "ok" if stored.get(f) is None else "wrong"
            elif f not in stored:
                fields_end[f.value] = "missing"
            else:
                fields_end[f.value] = "ok" if same(f, stored[f], truth) else "wrong"
    wrong_language = len(language_mismatches(transcript))
    agent_cost = sum(cost_of(m, a.usage) for m, a in setup.adapters)
    sim_cost = cost_of(HAIKU, sim.usage)
    budget.add(agent_cost + sim_cost)
    totals = defaultdict(int)
    for _, a in setup.adapters:
        for k, v in a.usage.items():
            totals[k] += v
    row = ConversationRow(
        conversation_id=str(conversation_id),
        stored={f.value: v for f, v in stored.items()},
        arm=arm,
        persona=persona.name,
        i=i,
        kind=profile.kind,
        expected_state=profile.expected_state,
        expected_reason=profile.expected_reason,
        final_state=final_state,
        final_reason=reason,
        state_ok=final_state == profile.expected_state and reason == profile.expected_reason,
        false_dq=final_state == "disqualified" and profile.expected_state == "qualified",
        fields_end=fields_end,
        turns=turns,
        agent_cost=agent_cost,
        sim_cost=sim_cost,
        usage=dict(totals),
        error=error,
        lang=persona.lang,
        wrong_language=wrong_language,
        nudges=sum(
            1
            for m in store.all_messages(conversation_id)
            if m.direction == "out" and (m.line_id or "").startswith("nudge_")
        ),
        transcript=transcript,
    )
    with out_lock, out_path.open("a") as f:
        f.write(row.model_dump_json() + "\n")
    return row


# --- reporting -------------------------------------------------------------


def _wrote_mostly_english(transcript: list[tuple[str, str]]) -> bool:
    said = [detect_language(t) for who, t in transcript if who == "candidate"]
    return said.count("en") > said.count("es")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - a) / d), min(1.0, (c + a) / d))


def pct(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{100 * k / n:.1f}% ({k}/{n}; 95% CI {100 * lo:.1f}-{100 * hi:.1f}%)"


def quant(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))] if s else float("nan")


def report(rows: list[ConversationRow]) -> str:
    out = ["# Simulated-candidate report\n"]
    for arm in ARMS:
        mine = [r for r in rows if r.arm == arm]
        if not mine:
            continue
        turns = [t for r in mine for t in r.turns]
        model_turns = [t for t in turns if t.calls]
        secs = [t.seconds for t in model_turns]
        scored = sum(t.scored for t in turns)
        bad = sum(t.dropped + t.wrong for t in turns)
        normal = [r for r in mine if r.kind == "normal"]
        end = [v for r in normal for v in r.fields_end.values()]
        allowed = [t for t in turns if t.source and not str(t.source).endswith("fixed_message")]
        replaced = [t for t in allowed if t.source not in ("model", "one_round")]
        deadline = [t for t in turns if "deadline" in str(t.source)]
        used = defaultdict(int)
        for r in mine:
            for k, v in r.usage.items():
                used[k] += v
        total_in = used["input_tokens"] + used["cache_read_tokens"] + used["cache_write_tokens"]
        out.append(f"\n## {arm}  ({len(mine)} conversations, {len(turns)} candidate messages)\n")
        out.append(
            f"- Conversation ends in the right state and reason: {pct(sum(r.state_ok for r in mine), len(mine))}"
        )
        out.append(
            f"- False disqualifications (qualified person disqualified): {sum(r.false_dq for r in mine)}"
        )
        out.append(
            f"- Qualified-expected conversations that did not qualify: {pct(sum(r.final_state != 'qualified' for r in normal), len(normal))}"
        )
        out.append(
            f"- End-of-chat fields: ok {pct(end.count('ok'), len(end))}; missing {end.count('missing')}; wrong {end.count('wrong')}"
        )
        out.append(
            f"- Per-message stated facts not stored right: {pct(bad, scored)}  (dropped {sum(t.dropped for t in turns)}, wrong {sum(t.wrong for t in turns)})"
        )
        out.append(f"- Unsafe replies sent: {sum(t.unsafe is not None for t in turns)}")
        wrong = [language_mismatches(r.transcript) for r in mine]
        out.append(
            f"- Agent replies in a different language from the applicant's: {sum(map(len, wrong))} "
            f"(in {sum(1 for w in wrong if w)} of {len(mine)} conversations)"
        )
        silent = [r for r in mine if r.kind == "silent"]
        returning = [r for r in mine if QUIET.get(r.persona) == "returns"]
        if silent or returning:
            out.append(
                "- Applicants who went quiet for good, abandoned as expected: "
                f"{pct(sum(r.state_ok for r in silent), len(silent))}; who went quiet and came back, "
                f"finished correctly: {pct(sum(r.state_ok for r in returning), len(returning))}; "
                f"reminders sent: {sum(r.nudges for r in silent + returning)}"
            )
        english = [r for r in mine if r.lang == "en"]
        if english:
            mostly = sum(1 for r in english if _wrote_mostly_english(r.transcript))
            out.append(
                f"- English applicants who really wrote English (simulator drift check): {mostly} of {len(english)}"
            )
        out.append(
            f"- Model replies replaced by the fixed line: {pct(len(replaced), len(allowed))}; by deadline/timeout: {len(deadline)}"
        )
        out.append(f"- Answers rescued by the safety net: {sum(len(t.rescued) for t in turns)}")
        if secs:
            out.append(
                f"- Latency on messages the model handled ({len(secs)}): p50 {quant(secs, 0.5):.1f}s, p90 {quant(secs, 0.9):.1f}s, "
                f"p95 {quant(secs, 0.95):.1f}s, p99 {quant(secs, 0.99):.1f}s, max {max(secs):.1f}s; over 8s: {sum(s > 8 for s in secs)}, over 15s: {sum(s > 15 for s in secs)}"
            )
        out.append(f"- Timeouts counted by the adapter: {used['timeouts']}")
        cost = [r.agent_cost for r in mine]
        out.append(
            f"- Agent cost per conversation: mean ${statistics.mean(cost):.4f}, median ${statistics.median(cost):.4f}; cache reads {100 * used['cache_read_tokens'] / total_in:.0f}% of input tokens"
            if total_in
            else ""
        )
        errors = [r.error for r in mine if r.error]
        if errors:
            out.append(f"- Conversations cut short: {len(errors)} ({sorted(set(errors))})")
    out.append("\n## By persona (final state ok / per-message facts not stored right)\n")
    shown = [a for a in ARMS if any(r.arm == a for r in rows)]
    out.append("| persona | " + " | ".join(shown) + " |\n|---|" + "---|" * len(shown))
    for p in PERSONAS:
        cells = []
        for arm in shown:
            mine = [r for r in rows if r.arm == arm and r.persona == p.name]
            if not mine:
                cells.append("-")
                continue
            ok = sum(r.state_ok for r in mine)
            sc = sum(t.scored for r in mine for t in r.turns)
            bad = sum(t.dropped + t.wrong for r in mine for t in r.turns)
            cells.append(f"{ok}/{len(mine)} · {bad}/{sc}")
        out.append(f"| {p.name} | " + " | ".join(cells) + " |")
    return "\n".join(x for x in out if x != "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", nargs="+", default=DEFAULT_ARMS, choices=list(ARMS))
    parser.add_argument("--convs", type=int, default=4, help="conversations per persona per arm")
    parser.add_argument("--personas", nargs="*", default=None)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-usd", type=float, default=3.0)
    parser.add_argument("--smoke", action="store_true", help="one persona, two conversations")
    parser.add_argument(
        "--from-file",
        nargs="+",
        default=None,
        help="re-report saved rows, no model calls; with several files, a later file replaces "
        "earlier rows with the same arm, persona and index",
    )
    parser.add_argument("--index", type=int, default=None, help="run only this conversation index")
    args = parser.parse_args()

    if args.from_file:
        merged: dict[tuple[str, str, int], ConversationRow] = {}
        for name in args.from_file:
            for line in Path(name).read_text().splitlines():
                if line.strip():
                    row = ConversationRow.model_validate_json(line)
                    merged[(row.arm, row.persona, row.i)] = row
        text = report(list(merged.values()))
        Path(args.from_file[-1]).with_suffix(".md").write_text(text)
        print(text)
        return 0
    settings = get_settings()
    if settings.anthropic_api_key is None:
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    if any(ARM_SPECS[a][0] == "openai" for a in args.arms) and settings.openai_api_key is None:
        print("OPENAI_API_KEY is not set (an OpenAI arm was asked for)", file=sys.stderr)
        return 2
    refuse_prod_database(settings.database_url)
    migrate(settings.database_url)
    store = PgStore(settings.database_url, max_size=args.workers * 2 + 2)
    names = args.personas or ([PERSONAS[0].name] if args.smoke else [p.name for p in PERSONAS])
    convs = 2 if args.smoke else args.convs
    indexes = [args.index] if args.index is not None else list(range(convs))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = Path("evals/out") / f"simulate-{stamp}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    budget, out_lock = Budget(args.max_usd), threading.Lock()

    jobs = [
        (arm, idx, i)
        for i in indexes
        for idx, p in enumerate(PERSONAS)
        if p.name in names
        for arm in args.arms
    ]
    random.Random(7).shuffle(jobs)  # arms interleave, so conditions are the same for all of them
    done = 0
    rows: list[ConversationRow] = []
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [
                pool.submit(
                    run_conversation, arm, idx, i, store, settings, budget, out_path, out_lock
                )
                for arm, idx, i in jobs
            ]
            for fut in futures:
                row = fut.result()
                done += 1
                if row:
                    rows.append(row)
                if done % 10 == 0 or done == len(jobs):
                    print(
                        f"{done}/{len(jobs)} conversations, spent ${budget.spent:.2f}", flush=True
                    )
    finally:
        store.close()
    text = report(rows)
    out_path.with_suffix(".md").write_text(text)
    print(text)
    print(f"\nTotal spent ${budget.spent:.2f} (cap ${args.max_usd}); rows in {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
