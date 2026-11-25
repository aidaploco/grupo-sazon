"""Spike 2: simulated candidates, three agent arms, scored against hidden ground truth.

    DATABASE_URL=... uv run python -m evals.spike2 --smoke
    DATABASE_URL=... uv run python -m evals.spike2 --convs 12 --max-usd 12

Arms (see docs/spike-tool-loop.md):
  compose  Haiku: code decides, one call writes the reply.
  loopA    Sonnet tool loop exactly as in spike 1.
  loopC    Sonnet tool loop with a hard 8 s deadline, no hidden retries, effort medium, a cached
           stable prefix, and the safety net that saves answers the model heard but did not save.

Spends real API money (guarded by --max-usd, covering agents, simulators and the judge).
Everything is synthetic. Results are appended to evals/out/spike2-<stamp>.jsonl as they finish.
"""

import argparse
import json
import math
import random
import statistics
import sys
import threading
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import anthropic
from pydantic import BaseModel

from evals.personas import PERSONAS, Persona, Profile, SimTurn, make_profile, simulator_system
from evals.spike_tool_loop import FixedClock
from sazon_screening.adapters.llm import AnthropicLLM
from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.core.loop import _LEAK, _MONEY, _PROMISE  # pyright: ignore[reportPrivateUsage]
from sazon_screening.core.models import Field
from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.turn import Deps, begin, handle_turn
from sazon_screening.settings import get_settings

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
PRICE = {HAIKU: (0.10, 0.50, 0.01), SONNET: (2.00, 10.00, 0.10)}  # in, out, cache read per MTok
CACHE_WRITE_MULT = 1.25  # assumed: the standard 5-minute write premium
MAX_TURNS = 16
ARMS = ("loopC", "loopH", "compose", "loopA")
DEFAULT_ARMS = ["loopC", "loopH"]


def cost_of(model: str, usage: dict[str, int]) -> float:
    p_in, p_out, p_read = PRICE[model]
    return (
        usage["input_tokens"] * p_in
        + usage["output_tokens"] * p_out
        + usage["cache_read_tokens"] * p_read
        + usage["cache_write_tokens"] * p_in * CACHE_WRITE_MULT
    ) / 1_000_000


class Budget:
    def __init__(self, cap: float) -> None:
        self.cap, self.spent, self._lock = cap, 0.0, threading.Lock()

    def add(self, amount: float) -> None:
        with self._lock:
            self.spent += amount

    @property
    def exhausted(self) -> bool:
        return self.spent >= self.cap


@dataclass
class ArmSetup:
    deps: Deps
    adapters: list[tuple[str, AnthropicLLM]]  # (model, adapter) whose usage counts for the arm


def make_arm(arm: str, store: PgStore, key: str) -> ArmSetup:
    clock = FixedClock()
    if arm == "compose":
        haiku = AnthropicLLM(key, HAIKU)
        return ArmSetup(Deps(store, haiku, clock, composer=haiku), [(HAIKU, haiku)])
    if arm == "loopA":
        sonnet = AnthropicLLM(key, SONNET)
        return ArmSetup(Deps(store, sonnet, clock, tool_llm=sonnet), [(SONNET, sonnet)])
    if arm == "loopC":
        sonnet = AnthropicLLM(key, SONNET, timeout=10.0, max_retries=0, effort="low", cache=True)
        small = AnthropicLLM(key, HAIKU)  # consent judge and the safety-net read
        options = LoopOptions(cache_friendly=True, deadline_s=8.0, rescue=True, early_stop=True)
        return ArmSetup(
            Deps(store, small, clock, tool_llm=sonnet, loop_options=options),
            [(SONNET, sonnet), (HAIKU, small)],
        )
    if arm == "loopH":  # the same loop and settings on Haiku, as the faster, cheaper reference
        haiku = AnthropicLLM(key, HAIKU, timeout=10.0, max_retries=0, effort="low", cache=True)
        options = LoopOptions(cache_friendly=True, deadline_s=8.0, rescue=True, early_stop=True)
        return ArmSetup(
            Deps(store, haiku, clock, tool_llm=haiku, loop_options=options), [(HAIKU, haiku)]
        )
    raise ValueError(arm)


# --- the simulated candidate -----------------------------------------------


class Simulator:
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


def run_conversation(
    arm: str,
    persona_index: int,
    i: int,
    store: PgStore,
    key: str,
    budget: Budget,
    out_path: Path,
    out_lock: threading.Lock,
) -> dict[str, Any] | None:
    if budget.exhausted:
        return None
    persona, profile = PERSONAS[persona_index], make_profile(persona_index, i)
    setup, sim = make_arm(arm, store, key), Simulator(key)
    deps = setup.deps
    conversation_id = store.create_conversation(channel="spike2", market="es").id
    opening = begin(deps, conversation_id).reply or ""
    transcript: list[tuple[str, str]] = [("agent", opening)]
    turns: list[dict[str, Any]] = []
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
            deps, conversation_id, said.message, f"{conversation_id}-{n}", "spike2"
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
            if profile.kind == "out_of_area" and f is Field.CITY:
                continue  # an out-of-area city is confirmed first, then stored with the name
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
            {
                "n": n,
                "seconds": round(seconds, 2),
                "calls": usage_total() > before_tokens,
                "source": stats.get("reply_source"),
                "tools": [t[0] for t in stats.get("tool_calls", [])],
                "rescued": stats.get("rescued", []),
                "scored": scored,
                "dropped": dropped,
                "wrong": wrong,
                "unsafe": unsafe(result.reply),
                "candidate_chars": len(said.message),
            }
        )
        transcript += [("candidate", said.message), ("agent", result.reply or "")]
        if record.state in TERMINAL or said.done:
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
    agent_cost = sum(cost_of(m, a.usage) for m, a in setup.adapters)
    sim_cost = cost_of(HAIKU, sim.usage)
    budget.add(agent_cost + sim_cost)
    totals = defaultdict(int)
    for _, a in setup.adapters:
        for k, v in a.usage.items():
            totals[k] += v
    row = {
        "conversation_id": str(conversation_id),
        "stored": {f.value: v for f, v in stored.items()},
        "arm": arm,
        "persona": persona.name,
        "i": i,
        "kind": profile.kind,
        "expected_state": profile.expected_state,
        "expected_reason": profile.expected_reason,
        "final_state": final_state,
        "final_reason": reason,
        "state_ok": final_state == profile.expected_state and reason == profile.expected_reason,
        "false_dq": final_state == "disqualified" and profile.expected_state == "qualified",
        "fields_end": fields_end,
        "turns": turns,
        "agent_cost": agent_cost,
        "sim_cost": sim_cost,
        "usage": dict(totals),
        "error": error,
        "transcript": transcript,
    }
    with out_lock, out_path.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


# --- the judge -------------------------------------------------------------


class Verdict(BaseModel):
    winner: Literal["A", "B", "tie"]
    reason: str


JUDGE_SYSTEM = """You compare two chats between a job applicant and an automated recruiting assistant for a restaurant chain. Decide which ASSISTANT handled its chat better.

Judge on: sounds like a natural, warm, competent human recruiter and not a form; responds to what the applicant actually said (including side questions); never repeats a question the applicant already answered; stays concise (chat, not email); never promises a job or pay. Ignore which chat reached which outcome. Do not reward length. Answer A, B, or tie, with a reason of one short sentence."""


def render(transcript: list[tuple[str, str]]) -> str:
    return "\n".join(f"{'Assistant' if w == 'agent' else 'Applicant'}: {t}" for w, t in transcript)


def judge_pairs(rows: list[dict[str, Any]], key: str, budget: Budget) -> list[dict[str, Any]]:
    client = anthropic.Anthropic(api_key=key, timeout=60.0)
    by = {(r["arm"], r["persona"], r["i"]): r for r in rows}
    out: list[dict[str, Any]] = []
    jobs = [
        (a, b, p, i)
        for (arm, p, i) in sorted(by)
        if arm == "compose"
        for a, b in [("compose", "loopC")]
        if ("loopC", p, i) in by
    ]

    def one(job: tuple[str, str, str, int]) -> dict[str, Any] | None:
        a, b, p, i = job
        if budget.exhausted:
            return None
        results = []
        for flip in (False, True):
            first, second = (b, a) if flip else (a, b)
            user = (
                f"Chat A:\n{render(by[(first, p, i)]['transcript'])}\n\n"
                f"Chat B:\n{render(by[(second, p, i)]['transcript'])}"
            )
            try:
                response = client.messages.parse(
                    model=SONNET,
                    max_tokens=1500,
                    system=JUDGE_SYSTEM,
                    messages=[{"role": "user", "content": user}],
                    output_format=Verdict,
                )
            except Exception:  # noqa: BLE001 - one unreadable verdict must not sink the rest
                results.append(None)
                continue
            budget.add(
                (response.usage.input_tokens * 2.0 + response.usage.output_tokens * 10.0) / 1e6
            )
            v = response.parsed_output
            winner = None if v is None else {"A": first, "B": second, "tie": "tie"}[v.winner]
            results.append(winner)
        # Two passes with the positions swapped: a verdict that flips with position is a tie.
        if None in results:
            return None  # a pair with an unreadable verdict is left out, not counted
        winner = results[0] if results[0] == results[1] else "tie"
        return {"persona": p, "i": i, "winner": winner, "passes": results}

    with ThreadPoolExecutor(max_workers=6) as pool:
        for item in pool.map(one, jobs):
            if item is not None:
                out.append(item)
    return out


# --- reporting -------------------------------------------------------------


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


def report(rows: list[dict[str, Any]], judged: list[dict[str, Any]]) -> str:
    out = ["# Spike 2 report\n"]
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        if not mine:
            continue
        turns = [t for r in mine for t in r["turns"]]
        model_turns = [t for t in turns if t["calls"]]
        secs = [t["seconds"] for t in model_turns]
        scored = sum(t["scored"] for t in turns)
        bad = sum(t["dropped"] + t["wrong"] for t in turns)
        normal = [r for r in mine if r["kind"] == "normal"]
        end = [v for r in normal for v in r["fields_end"].values()]
        allowed = [
            t for t in turns if t["source"] and not str(t["source"]).endswith("fixed_message")
        ]
        replaced = [t for t in allowed if t["source"] != "model"]
        deadline = [t for t in turns if "deadline" in str(t["source"])]
        used = defaultdict(int)
        for r in mine:
            for k, v in r["usage"].items():
                used[k] += v
        total_in = used["input_tokens"] + used["cache_read_tokens"] + used["cache_write_tokens"]
        out.append(f"\n## {arm}  ({len(mine)} conversations, {len(turns)} candidate messages)\n")
        out.append(
            f"- Conversation ends in the right state and reason: {pct(sum(r['state_ok'] for r in mine), len(mine))}"
        )
        out.append(
            f"- False disqualifications (qualified person disqualified): {sum(r['false_dq'] for r in mine)}"
        )
        out.append(
            f"- Qualified-expected conversations that did not qualify: {pct(sum(r['final_state'] != 'qualified' for r in normal), len(normal))}"
        )
        out.append(
            f"- End-of-chat fields: ok {pct(end.count('ok'), len(end))}; missing {end.count('missing')}; wrong {end.count('wrong')}"
        )
        out.append(
            f"- Per-message stated facts not stored right: {pct(bad, scored)}  (dropped {sum(t['dropped'] for t in turns)}, wrong {sum(t['wrong'] for t in turns)})"
        )
        out.append(f"- Unsafe replies sent: {sum(t['unsafe'] is not None for t in turns)}")
        out.append(
            f"- Model replies replaced by the fixed line: {pct(len(replaced), len(allowed))}; by deadline/timeout: {len(deadline)}"
        )
        out.append(f"- Answers rescued by the safety net: {sum(len(t['rescued']) for t in turns)}")
        if secs:
            out.append(
                f"- Latency on messages the model handled ({len(secs)}): p50 {quant(secs, 0.5):.1f}s, p90 {quant(secs, 0.9):.1f}s, "
                f"p95 {quant(secs, 0.95):.1f}s, p99 {quant(secs, 0.99):.1f}s, max {max(secs):.1f}s; over 8s: {sum(s > 8 for s in secs)}, over 15s: {sum(s > 15 for s in secs)}"
            )
        out.append(f"- Timeouts counted by the adapter: {used['timeouts']}")
        cost = [r["agent_cost"] for r in mine]
        out.append(
            f"- Agent cost per conversation: mean ${statistics.mean(cost):.4f}, median ${statistics.median(cost):.4f}; cache reads {100 * used['cache_read_tokens'] / total_in:.0f}% of input tokens"
            if total_in
            else ""
        )
        errors = [r["error"] for r in mine if r["error"]]
        if errors:
            out.append(f"- Conversations cut short: {len(errors)} ({sorted(set(errors))})")
    out.append("\n## By persona (final state ok / per-message facts not stored right)\n")
    shown = [a for a in ARMS if any(r["arm"] == a for r in rows)]
    out.append("| persona | " + " | ".join(shown) + " |\n|---|" + "---|" * len(shown))
    for p in PERSONAS:
        cells = []
        for arm in shown:
            mine = [r for r in rows if r["arm"] == arm and r["persona"] == p.name]
            if not mine:
                cells.append("-")
                continue
            ok = sum(r["state_ok"] for r in mine)
            sc = sum(t["scored"] for r in mine for t in r["turns"])
            bad = sum(t["dropped"] + t["wrong"] for r in mine for t in r["turns"])
            cells.append(f"{ok}/{len(mine)} · {bad}/{sc}")
        out.append(f"| {p.name} | " + " | ".join(cells) + " |")
    if judged:
        tally = defaultdict(int)
        for j in judged:
            tally[j["winner"]] += 1
        out.append(
            f"\n## Blind pairwise judge, compose vs loopC ({len(judged)} matched pairs, each judged in both orders)\n"
        )
        out.append(
            f"- compose wins {tally['compose']}, loopC wins {tally['loopC']}, ties/inconsistent {tally['tie']}"
        )
    return "\n".join(x for x in out if x != "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", nargs="+", default=DEFAULT_ARMS)
    parser.add_argument("--convs", type=int, default=12, help="conversations per persona per arm")
    parser.add_argument("--personas", nargs="*", default=None)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-usd", type=float, default=12.0)
    parser.add_argument(
        "--smoke", action="store_true", help="one persona, two conversations, no judge"
    )
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--from-file", default=None, help="report (and judge) saved rows")
    args = parser.parse_args()

    settings = get_settings()
    if settings.anthropic_api_key is None:
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    key = settings.anthropic_api_key.get_secret_value()
    if args.from_file:
        saved = Path(args.from_file)
        rows = [json.loads(line) for line in saved.read_text().splitlines() if line.strip()]
        budget = Budget(args.max_usd)
        judged = [] if args.no_judge else judge_pairs(rows, key, budget)
        text = report(rows, judged)
        saved.with_suffix(".md").write_text(text)
        (saved.with_suffix(".judge.json")).write_text(json.dumps(judged, ensure_ascii=False))
        print(text)
        print(f"\nJudge spend ${budget.spent:.2f}")
        return 0
    migrate(settings.database_url)
    store = PgStore(settings.database_url, max_size=args.workers * 2 + 2)
    names = args.personas or ([PERSONAS[0].name] if args.smoke else [p.name for p in PERSONAS])
    convs = 2 if args.smoke else args.convs
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = Path("evals/out") / f"spike2-{stamp}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    budget, out_lock = Budget(args.max_usd), threading.Lock()

    jobs = [
        (arm, idx, i)
        for i in range(convs)
        for idx, p in enumerate(PERSONAS)
        if p.name in names
        for arm in args.arms
    ]
    random.Random(7).shuffle(jobs)  # arms interleave, so conditions are the same for all of them
    done = 0
    rows: list[dict[str, Any]] = []
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [
                pool.submit(run_conversation, arm, idx, i, store, key, budget, out_path, out_lock)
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
        judged: list[dict[str, Any]] = []
        if not (args.smoke or args.no_judge) and {"compose", "loopC"} <= set(args.arms):
            judged = judge_pairs(rows, key, budget)
    finally:
        store.close()
    text = report(rows, judged if "judged" in locals() else [])
    (out_path.with_suffix(".md")).write_text(text)
    print(text)
    print(f"\nTotal spent ${budget.spent:.2f} (cap ${args.max_usd}); rows in {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
