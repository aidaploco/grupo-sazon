"""Review the tests by breaking the code on purpose.

    uv run python scripts/mutate.py            # every mutation, about 10 minutes, no model calls
    uv run python scripts/mutate.py silence    # only mutations whose name contains "silence"

Each mutation changes one thing in the source (flips a boundary, drops a condition, swaps a value),
runs the test suite, and puts the file back. A test run that fails, errors or hangs has noticed the
break (the mutant is "killed"). A run that still passes means the tests would not notice that bug
in the code (the mutant "survived"): a gap to close with a test, or a change that does not alter
behaviour, which the note says.

The list below is hand-picked, aimed at what the rules depend on: the silence schedule, the
sweeper's database rules, the resume path, the bare-yes rule, the input caps and the guard. It never
calls a model: the tests use fakes. The source is restored after each run, even on Ctrl-C.
"""

import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "sazon_screening"
TIMEOUT_S = 180  # a hang counts as noticed: CI would time out too


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str
    equivalent: str = ""  # why no test can tell this from the original, when that is so


M = Mutation
MUTATIONS = [
    # silence.py: the schedule
    M("silence: stall one tick late", "core/silence.py", "silent >= policy.stall_after", "silent > policy.stall_after"),
    M("silence: never stall", "core/silence.py", "return Stall() if silent >= policy.stall_after else None", "return None"),
    M("silence: abandon one tick late", "core/silence.py", "if silent >= policy.abandon_after:", "if silent > policy.abandon_after:"),
    M("silence: abandon never", "core/silence.py", "if silent >= policy.abandon_after:", "if False:"),
    M("silence: nudge before consent", "core/silence.py", "if record.consented_at is None:", "if False:"),
    M("silence: ignore the grace period", "core/silence.py", "if silent >= due + policy.grace:", "if False:"),
    M("silence: grace much too long", "core/silence.py", "if silent >= due + policy.grace:", "if silent >= due + policy.grace * 100:"),
    M("silence: send in quiet hours", "core/silence.py", "if silent < due or in_quiet_hours(now, record.market, policy):", "if silent < due:"),
    M("silence: 21:00 is not quiet", "core/silence.py", "hour >= policy.quiet_from or", "hour > policy.quiet_from or"),
    M("silence: 08:00 is still quiet", "core/silence.py", "hour < policy.quiet_until", "hour <= policy.quiet_until"),
    M("silence: Madrid read as UTC", "core/silence.py", 'ZoneInfo("Europe/Madrid")', 'ZoneInfo("UTC")'),
    M("silence: Mexico read as Madrid", "core/silence.py", 'ZoneInfo("America/Mexico_City")', 'ZoneInfo("Europe/Madrid")'),
    M("silence: stalled only", "core/silence.py", "(State.IN_PROGRESS, State.STALLED)", "(State.IN_PROGRESS,)"),
    M("silence: skipped nudges not counted", "core/silence.py", "index - sent", "0"),
    M("silence: second nudge starts from zero", "core/silence.py", "range(sent, len(policy.nudge_after))", "range(0, len(policy.nudge_after))"),
    M("silence: nudge in the wrong language", "core/silence.py", "line(line_id, record.language, market=record.market)", 'line(line_id, "es", market=record.market)'),
    # store_pg.py: the sweeper and the clock
    M("store: nudge count ignores skipped", "adapters/store_pg.py", "(action.skipped + 1, record.id, record.version)", "(1, record.id, record.version)"),
    M("store: one nudge key for every silence", "adapters/store_pg.py", 'f"{record.id}:nudge:{episode}:{action.index}"', 'f"{record.id}:nudge:{action.index}"'),
    M("store: abandoned without the reason", "adapters/store_pg.py", "Reason.SILENCE.value if target is State.ABANDONED else None", "None"),
    M("store: a reply keeps the nudge count", "adapters/store_pg.py", '"  nudges_sent = 0, "', '"  nudges_sent = nudges_sent, "'),
    M("store: any commit restarts the clock", "adapters/store_pg.py", '"                       ELSE pending_since END, "', '"                       ELSE now() END, "'),
    M("store: sweep ignores `only`", "adapters/store_pg.py", '"  AND (%s::uuid IS NULL OR c.id = %s) "', '"  AND (%s::uuid IS NULL OR c.id = %s OR TRUE) "'),
    M("store: sweep ignores a reply in flight", "adapters/store_pg.py", "AND m.created_at > %s) ", "AND m.created_at > %s AND FALSE) "),
    M("store: sweep takes any state", "adapters/store_pg.py", "WHERE c.state IN ('in_progress', 'stalled') ", "WHERE c.state IS NOT NULL ", equivalent="a pre-filter: decide() ignores every other state, and finished rows have no pending_since"),
    M("store: workers wait for each other", "adapters/store_pg.py", "%s FOR UPDATE SKIP LOCKED", "%s FOR UPDATE"),
    M("store: a bad row stops the sweep", "adapters/store_pg.py", "except Exception:  # noqa: BLE001 - one bad row must not stop the rest of the sweep", "except ZeroDivisionError:"),
    # turn.py: resuming and the caps
    M("turn: the reply is not marked as a return", "core/turn.py", "record, came_back = resumed, True", "record, came_back = resumed, False"),
    M("turn: resume loses the re-ask counts", "core/turn.py", "reask_counts=record.reask_counts,\n            notes=record.notes,\n        )\n    )\n    return result.record", "reask_counts={},\n            notes=record.notes,\n        )\n    )\n    return result.record"),
    M("turn: resume loses the pending question", "core/turn.py", "pending_field=record.pending_field,\n            pending_outcome=record.pending_outcome,\n            language=record.language,\n            reask_counts=record.reask_counts,\n            notes=record.notes,\n        )\n    )\n    return result.record", "pending_field=None,\n            pending_outcome=record.pending_outcome,\n            language=record.language,\n            reask_counts=record.reask_counts,\n            notes=record.notes,\n        )\n    )\n    return result.record"),
    M("turn: no length cap", "core/turn.py", "too_long = len(text) > MAX_INPUT_CHARS", "too_long = False"),
    M("turn: the stored text is not capped", "core/turn.py", "text = text[:MAX_INPUT_CHARS]", "text = text"),
    # loop.py and confirm.py: the bare yes, progress, the guard
    M("loop: a bare yes after silence confirms", "core/loop.py", 'verdict == "yes" and plan.resumed and is_bare_yes(run.text)', "False"),
    M("loop: every yes after silence is re-shown", "core/loop.py", 'verdict == "yes" and plan.resumed and is_bare_yes(run.text)', 'verdict == "yes" and plan.resumed'),
    M("loop: a bare yes counts only when not resumed", "core/loop.py", 'verdict == "yes" and plan.resumed and is_bare_yes(run.text)', 'verdict == "yes" and not plan.resumed and is_bare_yes(run.text)'),
    M("confirm: everything is a bare yes", "core/confirm.py", "return normalise(text) in _BARE_YES", "return True"),
    M("loop: never hand over for no progress", "core/loop.py", "NO_PROGRESS_MAX = 6", "NO_PROGRESS_MAX = 600"),
    M("loop: hand over one message late", "core/loop.py", "if count >= NO_PROGRESS_MAX:", "if count > NO_PROGRESS_MAX:"),
    M("loop: a flagged message is not dropped", "core/loop.py", 'dropped = verdict.label in ("injection", "abuse")', "dropped = False"),
    M("loop: abuse is not dropped", "core/loop.py", 'dropped = verdict.label in ("injection", "abuse")', 'dropped = verdict.label == "injection"'),
    M("loop: a dropped turn keeps its saves", "core/loop.py", "plan.writes.clear()", "pass"),
    M("loop: a dropped turn is not flagged", "core/loop.py", "    plan.flagged = True\n    run.resolved", "    run.resolved"),
    M("loop: a guard error blocks the turn", "core/loop.py", "return _Guarded(None, f\"{type(exc).__name__}\", time.monotonic() - started)", "raise"),
    # erasure and retention
    M("erase: the candidate row stays", "adapters/store_pg.py", '        conn.execute("DELETE FROM candidates WHERE id = %s", (candidate_id,))\n', "        pass\n"),
    M("erase: no audit event", "adapters/store_pg.py", "\"VALUES ('erased', %s, %s, %s)\",", "\"SELECT 1 WHERE %s::text IS NULL AND %s::uuid IS NULL AND %s::jsonb IS NULL\","),
    M("erase: the traces stay", "adapters/store_pg.py", '"DELETE FROM turn_traces WHERE conversation_id IN "', '"DELETE FROM turn_traces WHERE FALSE AND conversation_id IN "'),
    M("erase: a second erase writes a second event", "adapters/store_pg.py", "        if found is None:\n            return None\n", "        if found is None:\n            found = {}\n"),
    M("erase: the reason is not recorded", "adapters/store_pg.py", 'Jsonb({"reason": reason, "removed": removed})', 'Jsonb({"removed": removed})'),
    M("retention: recent messages do not count as activity", "adapters/store_pg.py", '"  COALESCE((SELECT max(m.created_at) FROM messages m WHERE m.conversation_id = v.id), "\n    "           v.started_at)) >= %(before)s"', '"  v.started_at) >= %(before)s"'),
    M("retention: activity never protects a candidate", "adapters/store_pg.py", "NOT EXISTS (\" + _ACTIVE_SINCE + \")", "NOT EXISTS (\" + _ACTIVE_SINCE + \" LIMIT 0)"),
    M("retention: no recheck under the lock", "adapters/store_pg.py", "if expired_before is not None and _active_since(conn, candidate_id, expired_before):", "if False:"),
    M("retention: a recent candidate with no conversation is expired", "adapters/store_pg.py", '"SELECT c.id FROM candidates c WHERE c.created_at < %(before)s "', '"SELECT c.id FROM candidates c WHERE TRUE "'),
    M("retention: the period is ignored", "worker.py", "clock.now() - timedelta(days=retention_days)", "clock.now()"),
    M("web: erase answers 200 for nobody", "web/app.py", "        if removed is None:\n            raise HTTPException(404, \"candidate not found\")\n", "        removed = removed or {}\n"),
    M("web: a chat erased mid-message is a server error", "web/app.py", "except (KeyError, psycopg.errors.ForeignKeyViolation):", "except KeyError:"),
    # recruiter actions
    M("action: a replay is applied again", "adapters/store_pg.py", "            if seen is not None:\n", "            if False:\n"),
    M("action: a reused request id for something else is accepted", "adapters/store_pg.py", "                if not same:\n", "                if False:\n"),
    M("action: a conversation still going can be acted on", "adapters/store_pg.py", "            if record.state not in TERMINAL:\n", "            if False:\n"),
    M("action: consent is not required", "adapters/store_pg.py", "            if record.consented_at is None:\n", "            if False:\n"),
    M("action: deciding the same thing twice is allowed", "adapters/store_pg.py", "                if record.disposition == target:\n", "                if False:\n"),
    M("action: no audit row", "adapters/store_pg.py", '"INSERT INTO audit_events "\n                "(action, actor, candidate_id, conversation_id, request_id, detail) "', '"SELECT 1 WHERE %s::text IS NULL AND %s::text IS NULL AND %s::uuid IS NULL AND %s::uuid IS NULL AND %s::text IS NULL AND %s::jsonb IS NULL OR 1 = 1 --"\n                "(action, actor, candidate_id, conversation_id, request_id, detail) "'),
    M("action: the audit row is not locked against a concurrent request", "adapters/store_pg.py", '"SELECT * FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,)', '"SELECT * FROM conversations WHERE id = %s", (conversation_id,)'),
    M("action: an override leaves no history row", "adapters/store_pg.py", "\"VALUES (%s, %s, %s, %s, 'recruiter', 'override', %s)\"", "\"SELECT %s, %s, %s, %s, 'recruiter', 'override', %s WHERE FALSE\""),
    M("action: the audit row records the new value", "adapters/store_pg.py", "            detail: dict[str, Any] = dict(wanted)\n", "            detail: dict[str, Any] = dict(wanted)\n            if value is not None:\n                detail['value'] = value.value\n"),
    M("web: an invalid override value is accepted", "web/app.py", "if result.outcome not in _OVERRIDABLE or nothing:", "if False:"),
    M("web: a refused action is a server error", "web/app.py", "        except ActionRefused as refused:\n            raise HTTPException(409, _REFUSALS[refused.code]) from None\n", "        except ActionRefused:\n            raise\n"),
    # one-round turns
    M("one round: a refused save still ends the round", "core/loop.py", '        if not all(o.startswith("accepted. Next question to ask") for o in run.outputs):\n            return False\n', "        pass\n"),
    M("one round: the model cannot ask to write the reply", "core/loop.py", "if not options.one_round or run.reply_needed or not run.outputs:", "if not options.one_round or not run.outputs:"),
    M("one round: a pending confirmation does not block it", "core/loop.py", "            and plan.pending_outcome is None\n", "", equivalent="a second guard: a pending confirmation makes the save's result not a plain accept"),
    M("one round: a flag does not block it", "core/loop.py", "            and not plan.flagged\n", "", equivalent="a second guard: the flag call's own result is not a plain accept"),
    M("one round: an unsure reading does not block it", "core/loop.py", "            and not run.staged\n", "", equivalent="a second guard: an unsure reading returns 'not saved yet', not a plain accept"),
    M("one round: a reaction that asks something is sent", "core/loop.py", 'or "?" in ack or "¿" in ack or check_reply(ack) is not None', "or check_reply(ack) is not None"),
    M("one round: the guard leaves the reaction in", "core/loop.py", "    plan.reply_text, plan.reply_vars, plan.ack = None, {}, None\n", "    plan.reply_text, plan.reply_vars = None, {}\n", equivalent="a second guard: the reaction is only attached to an ask line, and a drop sends a redirect"),
    # analytics
    M("analytics: an abandoned conversation counts as completed", "adapters/store_pg.py", "COMPLETED = (State.QUALIFIED, State.DISQUALIFIED, State.NEEDS_REVIEW)", "COMPLETED = (State.QUALIFIED, State.DISQUALIFIED, State.NEEDS_REVIEW, State.ABANDONED)"),
    M("analytics: needs_review does not count as completed", "adapters/store_pg.py", "COMPLETED = (State.QUALIFIED, State.DISQUALIFIED, State.NEEDS_REVIEW)", "COMPLETED = (State.QUALIFIED, State.DISQUALIFIED)"),
    M("analytics: the range start is excluded", "adapters/store_pg.py", '"(started_at >= %(start)s OR', '"(started_at > %(start)s OR'),
    M("analytics: the range end is included", "adapters/store_pg.py", "AND (started_at < %(end)s OR", "AND (started_at <= %(end)s OR"),
    M("analytics: the duration covers every state", "adapters/store_pg.py", '" AND state = ANY(%(done)s) "', '" AND state <> \'\' "'),
    M("analytics: the median is an average", "adapters/store_pg.py", '"  percentile_cont(0.5) WITHIN GROUP "\n                "    (ORDER BY extract(epoch FROM ended_at - started_at)) AS median "', '"  avg(extract(epoch FROM ended_at - started_at)) AS median "'),
    M("analytics: a never-consented applicant is placed at a question", "adapters/store_pg.py", "CASE WHEN consented_at IS NULL THEN 'consent' ", "CASE WHEN FALSE THEN 'consent' "),
    M("analytics: quiet applicants are counted as having left", "adapters/store_pg.py", 'kind = "abandoned" if row["state"] == "abandoned" else "quiet"', 'kind = "abandoned"'),
    M("analytics: reasons come from every state", "adapters/store_pg.py", "\" AND state = 'disqualified' \"", "\" AND outcome_reason IS NOT NULL \""),
    M("analytics: an empty period has a rate of zero", "adapters/store_pg.py", "completed / started if started else None", "completed / max(started, 1)"),
    M("web: an empty range is accepted", "web/app.py", "start >= end:", "start > end:"),
    M("override: the marker is not shown", "core/summary.py", 'return f"{shown} (edited by recruiter)" if item.edited_by else shown', "return shown"),
    M("override: every answer is marked", "core/summary.py", 'if item.edited_by else shown', 'if True else shown'),
    M("override: a recruiter's edit is not marked in the record", "web/app.py", '            edited_by="recruiter",\n', ""),
    M("override: the reason is not stored", "adapters/store_pg.py", "                        (reason or \"\").strip(),\n", "                        None,\n"),
    M("override: no reason needed", "adapters/store_pg.py", 'if action == "override" and not (reason and reason.strip()):', "if False:"),
    M("override: the reason goes into the audit row", "adapters/store_pg.py", "            detail: dict[str, Any] = dict(wanted)\n", "            detail: dict[str, Any] = dict(wanted)\n            detail['reason'] = reason\n"),
    M("web: a blank reason is accepted", "web/app.py", "if not reason or len(reason) > MAX_REASON_CHARS:", "if False:"),
    M("web: the reason is not in the timeline", "web/app.py", '+ (f" because: {h[\'reason\']}" if h["reason"] else "")', '+ ""'),
    M("summary: a platform the candidate answered is flagged too", "core/summary.py", "        and not platform.raw\n", "        and True\n"),
    M("summary: a skipped platform is never flagged", "core/summary.py", "        and years.value > 0\n", "        and years.value > 99\n"),
    M("web: a recruiter cannot set the platform to none", "web/app.py", "nothing = result.value is None and body.field is not Field.EXPERIENCE_PLATFORM", "nothing = result.value is None"),
    # worker.py
    M("worker: the sweep ignores the stall limit", "worker.py", "due_before=now - policy.stall_after,", "due_before=now,", equivalent="a pre-filter: decide() applies the stall limit itself"),
]  # fmt: skip


def run_tests() -> tuple[bool, str]:
    """True when the suite still passes (the mutant survived)."""
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "tests"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return False, "hung"
    tail = [line for line in done.stdout.splitlines() if line.startswith("FAILED")]
    return done.returncode == 0, tail[0][:110] if tail else f"exit {done.returncode}"


def main() -> int:
    pattern = sys.argv[1] if len(sys.argv) > 1 else ""
    chosen = [m for m in MUTATIONS if pattern in m.name]
    baseline_ok, why = run_tests()
    if not baseline_ok:
        print(f"the tests do not pass on the unmodified code ({why}); fix that first")
        return 2
    survivors: list[Mutation] = []
    for m in chosen:
        path = SRC / m.file
        original = path.read_text()
        if original.count(m.old) != 1:
            print(f"SKIP   {m.name}: the text to change is found {original.count(m.old)} times")
            survivors.append(m)
            continue
        started = time.monotonic()
        try:
            path.write_text(original.replace(m.old, m.new, 1))
            survived, why = run_tests()
        finally:
            path.write_text(original)
        print(
            f"{'SURVIVED' if survived else 'killed  '} {m.name}  [{time.monotonic() - started:.0f}s] {'' if survived else why}"
        )
        if survived and not m.equivalent:
            survivors.append(m)
        elif survived:
            print(f"         equivalent: {m.equivalent}")
    print(f"\n{len(chosen) - len(survivors)}/{len(chosen)} mutations noticed by the tests")
    for m in survivors:
        print(f"  not noticed: {m.name}")
    return 1 if survivors else 0


if __name__ == "__main__":
    raise SystemExit(main())
