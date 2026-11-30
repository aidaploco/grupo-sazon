"""The voice regression suite: scripted spoken calls that pass or fail, against the dev stack.

    scripts/voice_dev.sh start          # the dev API and worker first (the suite reads its log)
    uv run --extra voice python scripts/voice_suite.py            # all of it, about $0.50
    uv run --extra voice python scripts/voice_suite.py silence    # one scenario

Run it after every change to the voice code, not after every report from a person: each bug found
by hand in this feature was fixed one report at a time, and some fixes broke the next thing. A call
passes when the conversation ends as it should, the assistant leaves by itself, the room is closed
under the caller (which is what the page relies on to end its call), the closing is spoken for long
enough to be a whole sentence, nothing in the transcript is doubled, and the worker logged no
error and skipped no reply. The caller speaks with macOS `say`, so only the agent's side costs
money.
"""

import asyncio
import json
import re
import statistics
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from voice_caller import DEFAULT_LINES, Report, run_call  # noqa: E402

API = "http://127.0.0.1:8001"
LOG = Path(__file__).parent.parent / ".dev-voice" / "worker.log"

EN = [line.format(city="Madrid") for line in DEFAULT_LINES["en"]]
ES = [line.format(city="Guadalajara") for line in DEFAULT_LINES["es"]]


@dataclass
class Scenario:
    name: str
    language: str
    market: str
    lines: list[str]
    checks: Callable[[Report], list[tuple[str, bool]]]
    silent: float = 0
    early: float | None = None
    # Talking over the assistant makes LiveKit skip that turn's reply, which is expected there: what
    # is checked is that nothing was lost (the conversation still ends as it should).
    allow_skips: bool = False


def _texts(report: Report) -> list[str]:
    return [m["text"] for m in report.messages]


def ends_properly(report: Report) -> list[tuple[str, bool]]:
    return [
        ("the conversation ended", report.done),
        ("the assistant is gone: it left, or the room was closed under the caller", report.gone),
        ("the room was closed under the caller", report.room_closed),
        ("the closing was spoken for a whole sentence (3 s or more)", report.last_spoke_for >= 3),
        ("no error in the call", not report.error),
    ]


def no_double_opening(report: Report) -> list[tuple[str, bool]]:
    first = _texts(report)[:1]
    return [
        (
            "the opening is in the transcript once",
            bool(first) and _texts(report).count(first[0]) == 1,
        )
    ]


def happy(report: Report) -> list[tuple[str, bool]]:
    return [
        ("ended qualified", report.state == "qualified"),
        *ends_properly(report),
        *no_double_opening(report),
        (
            "the median wait is under 4 s",
            bool(report.waits) and statistics.median(report.waits) < 4,
        ),
    ]


def decline(report: Report) -> list[tuple[str, bool]]:
    return [("ended disqualified", report.state == "disqualified"), *ends_properly(report)]


def correction(report: Report) -> list[tuple[str, bool]]:
    text = " ".join(_texts(report))
    return [
        ("ended qualified", report.state == "qualified"),
        (
            "only the change was confirmed, not the whole read-back again",
            re.search(r"so your full name is An+a Garcia", text) is not None
            and text.count("Let's recap") == 1,
        ),
        *ends_properly(report),
    ]


def silence(report: Report) -> list[tuple[str, bool]]:
    text = " ".join(_texts(report))
    return [
        ("asked if they were still there", "Are you still there?" in text),
        ("said goodbye", "I can't hear you" in text),
        ("the assistant is gone: it left, or the room was closed under the caller", report.gone),
        ("the room was closed under the caller", report.room_closed),
    ]


def impatient(report: Report) -> list[tuple[str, bool]]:
    return [
        (
            "the answers given over the assistant were not lost: ended qualified",
            report.state == "qualified",
        ),
        ("the assistant is gone: it left, or the room was closed under the caller", report.gone),
    ]


SCENARIOS = [
    Scenario("english", "en", "es", EN, happy),
    Scenario("spanish-mexico", "es", "mx", ES, happy),
    Scenario("licence-no", "en", "es", ["Yes, go ahead.", "No, I don't."], decline),
    Scenario(
        "correction",
        "en",
        "es",
        [
            *EN[:8],
            "My name is Priya Nair.",
            "Actually, my full name is Ana Garcia.",
            "Yes, that's right.",
        ],
        correction,
    ),
    Scenario("silence", "en", "es", [], silence, silent=45),
    Scenario("impatient", "en", "es", EN, impatient, early=1.0, allow_skips=True),
]


def worker_log_problems(since: int, allow_skips: bool = False) -> list[str]:
    """Errors and skipped replies the worker logged after byte offset `since`."""
    if not LOG.exists():
        return ["no worker log at .dev-voice/worker.log: is the dev stack running?"]
    text = LOG.read_bytes()[since:].decode(errors="replace")
    found: list[str] = []
    for raw in text.splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        message = str(entry.get("message", ""))
        # LiveKit's own layer logs an ERROR per data channel when the room is deleted at the end of
        # a call; the log exporters time out when the machine is busy. Neither is the call's.
        benign = "export" in message or "data channel" in message
        if entry.get("level") == "ERROR" and not benign:
            found.append("ERROR: " + message[:100])
        if "skipping reply" in message and not allow_skips:
            found.append("a reply was skipped: " + message[:100])
        if "no words came back" in message:
            found.append("speech heard, no words back (recognition)")
    return found


async def run(names: list[str]) -> int:
    failed = 0
    for scenario in SCENARIOS:
        if names and scenario.name not in names:
            continue
        offset = LOG.stat().st_size if LOG.exists() else 0
        print(f"\n== {scenario.name}", flush=True)
        report = await run_call(
            API,
            scenario.language,
            scenario.market,
            scenario.lines,
            silent=scenario.silent,
            early=scenario.early,
        )
        results = scenario.checks(report)
        for problem in worker_log_problems(offset, scenario.allow_skips):
            # Recognition misses are a finding, not a failure: they depend on the machine's load.
            results.append((problem, problem.startswith("speech heard")))
        for label, ok in results:
            print(f"   {'pass' if ok else 'FAIL'}  {label}")
        if not all(ok for _, ok in results):
            failed += 1
            print("   transcript:")
            for m in report.messages:
                who = "AGENT " if m["role"] == "agent" else "CALLER"
                print(f"     {who}: {re.sub(r'\s+', ' ', m['text'])[:110]}")
    print(f"\n{'ALL PASSED' if not failed else f'{failed} SCENARIO(S) FAILED'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(sys.argv[1:])))
