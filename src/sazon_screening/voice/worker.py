"""The voice worker: LiveKit takes the call, Deepgram hears and speaks, `handle_turn` decides.

    docker compose --profile voice up         # with the stack
    uv run --extra voice python -m sazon_screening.voice start      # natively

The page creates the conversation and asks the API for a token; joining the room dispatches this
worker with the conversation id. Each heard sentence goes through `Call.hear`, which is the same
`handle_turn` the text chat uses. LiveKit's own model slot is never used: the reply is produced by
overriding `llm_node`.
"""

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field, replace
from functools import lru_cache
from uuid import UUID

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess, cli, llm
from livekit.plugins import deepgram, silero

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import Lang, Market
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings, get_settings
from sazon_screening.voice.call import (
    Call,
    MissWatch,
    SilenceWatch,
    answer_to_switch,
    english_evidence,
    switch_request,
)
from sazon_screening.voice.spoken import CALL_LINES, HANDOFF
from sazon_screening.voice.terms import KEYTERMS
from sazon_screening.wiring import build_agent

log = logging.getLogger("sazon.voice")

# One voice per language, the same for both Spanish markets (Javier, a Mexican voice that also
# speaks English, chosen by ear). Recognition is pinned to the language, and to the market's variety
# for Spanish; "multi" heard "por la noche" as Italian in a scripted call.
_TTS = {"en": "aura-2-thalia-en", "es": "aura-2-javier-es"}
_STT = {
    ("en", "es"): "en-US",
    ("en", "mx"): "en-US",
    ("es", "es"): "es",
    ("es", "mx"): "es-419",
}


@dataclass
class CallState:
    """What the steps of one call share."""

    language: Lang  # the language being spoken now
    market: Market
    key: str  # the speech key
    switch: bool = False  # hand over to the other language's voice when asked or needed
    stt_language: str | None = None  # a diagnostic override of the recognition language
    # Set while the new voice's "shall we continue in Spanish?" is waiting for its answer. That
    # answer is read in code and never reaches the screening, where a "sí" would be saved as one.
    pending_switch: Lang | None = None
    declined: bool = False  # they said no to a hand-over: do not offer again unasked
    misses: MissWatch = field(default_factory=MissWatch)


def speech_for(state: CallState, language: Lang) -> dict:
    """The recognition and the voice for a language: they belong to the step, not to the call."""
    return {
        "stt": deepgram.STT(
            model="nova-3",
            language=state.stt_language or _STT[(language, state.market)],
            keyterms=KEYTERMS,
            api_key=state.key,
        ),
        "tts": deepgram.TTS(model=_TTS[language], api_key=state.key),
    }


@lru_cache
def _runtime() -> tuple[Settings, PgStore, Deps]:
    # Voice always runs one-round: a plain answer is one model call, which is most of the wait the
    # caller feels (docs/one-round.md). The text chat keeps whatever ONE_ROUND says.
    settings = get_settings().model_copy(update={"one_round": True})
    store = PgStore(settings.database_url, max_size=4)
    return settings, store, replace(build_agent(settings, store).deps, keep_language=True)


class _NoModel(llm.LLM):
    """LiveKit will not answer a caller without a model in the session, though `llm_node` below
    produces every reply itself. This one is never asked anything."""

    def chat(self, *args, **kwargs):  # pragma: no cover
        raise RuntimeError("replies come from handle_turn, not from a LiveKit model")


def _last_user_text(chat_ctx) -> str:
    for item in reversed(chat_ctx.items):
        if getattr(item, "role", None) == "user":
            return item.text_content or ""
    return ""


async def hang_up_after_speech(session: AgentSession) -> None:
    """Hang up once what is being said has been spoken, all of it.

    The first version hung up at the first moment the agent looked idle, which is also between two
    sentences of the same reply: "All set," was said and the rest never was. Now it waits for the
    speech to start, for its playout to finish, and for 0.6 s of quiet.
    """
    try:
        async with asyncio.timeout(60):
            for _ in range(300):  # up to 15 s for the speech to start
                if session.agent_state == "speaking":
                    break
                await asyncio.sleep(0.05)
            quiet = 0
            while quiet < 12:
                speech = session.current_speech
                if speech is not None and not speech.done():
                    await speech.wait_for_playout()
                quiet = quiet + 1 if session.agent_state != "speaking" else 0
                await asyncio.sleep(0.05)
    except TimeoutError:
        log.warning("the speech never finished playing: hanging up anyway")
    log.info("hanging up")
    # Not shutdown(): it drains first, and nothing here ever finished draining, so the caller was
    # left in the room with the session half closed. Everything has been spoken by now anyway.
    await session.aclose()


class Screener(Agent):
    """One language's step of a call. Changing language is a handoff to another one of these:
    the speech services differ per step, as in the clinic repo (ADR-0011)."""

    def __init__(
        self,
        call: Call,
        state: CallState,
        language: Lang,
        line: str | None = None,
        line_id: str = "opening",
        ask_pending: bool = False,
    ) -> None:
        super().__init__(
            instructions="unused: every reply comes from handle_turn", **speech_for(state, language)
        )
        self.call, self.state, self.line, self.ask_pending = call, state, line, ask_pending
        self.line_id = line_id
        self.lang: Lang = language
        self._tasks: list[asyncio.Task[None]] = []

    def _say(self, text: str, line_id: str):
        """Say a line that is not a reply, and keep it in the transcript: everything the caller
        heard should be there, and a wrong line (the wrong language named) shows up."""
        log.info("saying %s in %s", line_id, self.lang)
        self._start(asyncio.to_thread(self.call.record_spoken, text, line_id, self.lang))
        return self.session.say(text, allow_interruptions=False)

    async def on_enter(self) -> None:
        self.state.language = self.lang
        self.state.misses.heard()
        if self.line:
            self._say(self.line, self.line_id)
        if self.ask_pending:
            # After a refused change: carry on where we were, in the language we came back to.
            question = await asyncio.to_thread(self.call.pending_question, self.lang)
            if question:
                self._say(question, "handover_question")

    async def llm_node(self, chat_ctx, tools, model_settings):
        text = _last_user_text(chat_ctx)
        state = self.state
        if state.pending_switch is not None:
            verdict = answer_to_switch(text, self.lang)
            state.pending_switch = None
            if verdict == "no":
                state.declined = True
                self._start(self._hand_over("en" if self.lang == "es" else "es", declined=True))
                return
            # Yes, or they simply carried on in this language: it is theirs from here on.
            await asyncio.to_thread(self.call.set_language, self.lang)
            if verdict == "yes":
                question = await asyncio.to_thread(self.call.pending_question, self.lang)
                if question:
                    self._start(
                        asyncio.to_thread(
                            self.call.record_spoken, question, "handover_question", self.lang
                        )
                    )
                    yield question
                return
        elif state.switch:
            wanted = switch_request(text, self.lang)
            if (
                wanted is None
                and self.lang == "es"
                and not state.declined
                and english_evidence(text)
            ):
                wanted = "en"  # they plainly spoke English in a Spanish call
            if wanted is not None:
                # Not part of the screening: it never reaches handle_turn. The swap runs in its
                # own task, after the current line is spoken.
                self._start(self._hand_over(wanted))
                return
        heard = await asyncio.to_thread(self.call.hear, text)
        if heard.text:
            if heard.done:
                self._start(hang_up_after_speech(self.session))
            yield heard.text

    def _start(self, coroutine) -> None:
        self._tasks.append(asyncio.create_task(coroutine))

    async def hand_over(self, target: Lang, *, trouble: bool = False) -> None:
        """Offer the other language (also used when the caller could not be understood)."""
        await self._hand_over(target, trouble=trouble)

    async def _hand_over(
        self, target: Lang, *, trouble: bool = False, declined: bool = False
    ) -> None:
        session, state = self.session, self.state
        log.info(
            "handing over from %s to %s%s", self.lang, target, " (declined)" if declined else ""
        )
        words = HANDOFF[self.lang]
        kind = "decline" if declined else "trouble" if trouble else "out"
        out = self._say(words[kind], f"handover_{kind}")
        await out.wait_for_playout()
        if declined:
            line_id = "handover_back"
        else:
            state.pending_switch = target
            line_id = "handover_in"
        session.update_agent(
            Screener(
                self.call,
                state,
                target,
                line=HANDOFF[target][line_id.removeprefix("handover_")],
                line_id=line_id,
                ask_pending=declined,
            )
        )


server = AgentServer()


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name=os.environ.get("VOICE_AGENT_NAME", "sazon-voice"))
async def entry(ctx: JobContext) -> None:
    settings, store, deps = _runtime()
    try:
        conversation_id = UUID(json.loads(ctx.job.metadata or "{}")["conversation_id"])
        record = store.get_conversation(conversation_id)
    except (KeyError, ValueError, TypeError):
        log.warning("a call came in without a known conversation: ignored")
        return
    call = Call(deps, store, conversation_id)
    if call.finished() or settings.deepgram_api_key is None:
        log.warning("not taking the call: finished conversation or no speech key")
        return
    state = CallState(
        record.language,
        record.market,
        settings.deepgram_api_key.get_secret_value(),
        switch=settings.voice_language_switch,
        stt_language=settings.voice_stt_language,
    )
    await ctx.connect()
    session = AgentSession(
        vad=ctx.proc.userdata["vad"],
        llm=_NoModel(),
        turn_handling={
            "endpointing": {"min_delay": 0.5, "max_delay": 1.2},
            # Nothing is said over a caller who is thinking or being answered: handle_turn has
            # already saved the state when the reply starts, so a cut-off question would be lost.
            "interruption": {"enabled": False, "discard_audio_if_uninterruptible": False},
            # A turn must not be committed on a partial transcript.
            "preemptive_generation": {"enabled": False},
        },
        user_away_timeout=settings.voice_silence_s,
    )
    agent = Screener(call, state, record.language, line=call.opening())
    closed = asyncio.Event()
    silence = SilenceWatch()
    ending: list[asyncio.Task[None]] = []  # kept: a task nobody holds can be collected mid-way

    def say_recorded(text: str, line_id: str) -> None:
        """A guard's line: spoken, and in the transcript."""
        log.info("saying %s in %s", line_id, state.language)
        asyncio.create_task(
            asyncio.to_thread(store.record_spoken, conversation_id, text, line_id, state.language)
        )
        session.say(text, allow_interruptions=False)

    def say_and_hang_up(text: str, line_id: str) -> None:
        if ending:
            return
        say_recorded(text, line_id)
        ending.append(asyncio.create_task(hang_up_after_speech(session)))

    async def _second_chance() -> None:
        # LiveKit reports "away" once, not again while they stay quiet, so the second look is ours.
        await asyncio.sleep(settings.voice_silence_s + 3)  # +3: the question itself takes a moment
        if session.user_state == "away" and silence.quiet() == "hang_up":
            say_and_hang_up(CALL_LINES[state.language]["silent_goodbye"], "silent_goodbye")

    rechecks: list[asyncio.Task[None]] = []

    @session.on("user_state_changed")
    def _quiet_or_back(event) -> None:
        if event.new_state == "away":
            if silence.quiet() == "ask":
                say_recorded(CALL_LINES[state.language]["still_there"], "still_there")
                rechecks.append(asyncio.create_task(_second_chance()))
            else:
                say_and_hang_up(CALL_LINES[state.language]["silent_goodbye"], "silent_goodbye")
        elif event.new_state == "speaking":
            silence.spoke()

    # What the call looked like, without the words (those are personal data and are stored in the
    # transcript anyway): when the caller was heard, when words came back, and when speech was
    # heard but no words came. That last one is the sign of recognition failing.
    heard = {"speech_at": 0.0, "words_at": 0.0, "overlap": 0.0}

    @session.on("user_state_changed")
    def _log_user_state(event) -> None:
        log.info("caller %s -> %s", event.old_state, event.new_state)
        now = asyncio.get_running_loop().time()
        if event.new_state == "speaking":
            heard["speech_at"] = now
            # Speech over the assistant comes back with no words and is not a language problem.
            heard["overlap"] = 1.0 if session.agent_state != "listening" else 0.0
        elif event.old_state == "speaking" and event.new_state == "listening":
            # Words can arrive up to about two seconds after the speech ends.
            asyncio.get_running_loop().call_later(3.0, _check_words, heard["speech_at"])

    def _check_words(speech_at: float) -> None:
        if heard["words_at"] >= speech_at:
            return
        if heard["speech_at"] == speech_at and heard["overlap"]:
            log.info("speech over the assistant came back with no words (not counted)")
            return
        log.warning("speech was heard but no words came back (recognition missed it)")
        # In an English call, Spanish is what that sounds like to the recogniser. Two in a row:
        # offer Spanish rather than let them repeat themselves into the void.
        current = session.current_agent
        if (
            state.switch
            and state.language == "en"
            and not state.declined
            and state.pending_switch is None
            and isinstance(current, Screener)
            and session.agent_state == "listening"
            and state.misses.missed()
        ):
            offers.append(asyncio.create_task(current.hand_over("es", trouble=True)))

    offers: list[asyncio.Task[None]] = []

    @session.on("user_input_transcribed")
    def _log_words(event) -> None:
        heard["words_at"] = asyncio.get_running_loop().time()
        state.misses.heard()
        log.info(
            "words %s (%d characters, %s)",
            "final" if event.is_final else "partial",
            len(event.transcript),
            event.language,
        )
        if settings.voice_log_transcripts and event.is_final:
            log.info("DIAGNOSTIC heard (%s): %s", event.language, event.transcript)

    @session.on("agent_state_changed")
    def _log_agent_state(event) -> None:
        log.info("assistant %s -> %s", event.old_state, event.new_state)

    async def _time_limit() -> None:
        await asyncio.sleep(settings.voice_max_call_s)
        say_and_hang_up(CALL_LINES[state.language]["time_limit"], "time_limit")

    limit = asyncio.create_task(_time_limit())

    @session.on("close")
    def _closed(_event) -> None:
        limit.cancel()
        closed.set()

    await session.start(agent=agent, room=ctx.room)
    await closed.wait()
    # End the room, not only our side of it: a caller left alone in a room is still "on a call" to
    # their browser, and had to hang up themselves after the closing line.
    try:
        await ctx.delete_room()
    except Exception:  # noqa: BLE001
        log.warning("could not delete the room; leaving it")
    ctx.shutdown(reason="the call ended")


def main() -> None:
    settings = get_settings()
    # LiveKit's own command line reads these from the environment.
    for name, value in (
        ("LIVEKIT_URL", settings.livekit_url),
        ("LIVEKIT_API_KEY", settings.livekit_api_key),
        ("LIVEKIT_API_SECRET", settings.livekit_api_secret),
    ):
        if value is not None:
            os.environ[name] = value if isinstance(value, str) else value.get_secret_value()
    cli.run_app(server)
