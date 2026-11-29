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
from dataclasses import dataclass, replace
from functools import lru_cache
from uuid import UUID

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess, cli, llm
from livekit.plugins import deepgram, silero

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import Lang, Market
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings, get_settings
from sazon_screening.voice.call import Call, SilenceWatch, switch_request
from sazon_screening.voice.spoken import CALL_LINES, HANDOFF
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
    """What the steps of one call share: which language is being spoken now."""

    language: Lang
    market: Market
    key: str  # the speech key
    switch: bool = False  # hand over to the other language's voice when asked


def speech_for(state: CallState, language: Lang) -> dict:
    """The recognition and the voice for a language: they belong to the step, not to the call."""
    return {
        "stt": deepgram.STT(
            model="nova-3", language=_STT[(language, state.market)], api_key=state.key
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
        self, call: Call, state: CallState, language: Lang, line: str | None = None
    ) -> None:
        super().__init__(
            instructions="unused: every reply comes from handle_turn", **speech_for(state, language)
        )
        self.call, self.state, self.line = call, state, line
        self.lang: Lang = language
        self._tasks: list[asyncio.Task[None]] = []

    async def on_enter(self) -> None:
        self.state.language = self.lang
        if self.line:
            self.session.say(self.line, allow_interruptions=False)

    async def llm_node(self, chat_ctx, tools, model_settings):
        text = _last_user_text(chat_ctx)
        wanted = switch_request(text, self.lang) if self.state.switch else None
        if wanted is not None:
            # Not part of the screening: it never reaches handle_turn, where a "sí" would be saved
            # as an answer. The swap runs in its own task, after the current line is spoken.
            self._tasks.append(asyncio.create_task(self._hand_over(wanted)))
            return
        heard = await asyncio.to_thread(self.call.hear, text)
        if heard.text:
            if heard.done:
                self._tasks.append(asyncio.create_task(hang_up_after_speech(self.session)))
            yield heard.text

    async def _hand_over(self, target: Lang) -> None:
        session = self.session
        log.info("handing over from %s to %s", self.lang, target)
        out = session.say(HANDOFF[self.lang]["out"], allow_interruptions=False)
        await out.wait_for_playout()
        session.update_agent(Screener(self.call, self.state, target, line=HANDOFF[target]["in"]))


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

    def say_and_hang_up(text: str) -> None:
        if ending:
            return
        log.info("saying goodbye, then hanging up")
        session.say(text, allow_interruptions=False)
        ending.append(asyncio.create_task(hang_up_after_speech(session)))

    async def _second_chance() -> None:
        # LiveKit reports "away" once, not again while they stay quiet, so the second look is ours.
        await asyncio.sleep(settings.voice_silence_s + 3)  # +3: the question itself takes a moment
        if session.user_state == "away" and silence.quiet() == "hang_up":
            say_and_hang_up(CALL_LINES[state.language]["silent_goodbye"])

    rechecks: list[asyncio.Task[None]] = []

    @session.on("user_state_changed")
    def _quiet_or_back(event) -> None:
        if event.new_state == "away":
            if silence.quiet() == "ask":
                session.say(CALL_LINES[state.language]["still_there"], allow_interruptions=False)
                rechecks.append(asyncio.create_task(_second_chance()))
            else:
                say_and_hang_up(CALL_LINES[state.language]["silent_goodbye"])
        elif event.new_state == "speaking":
            silence.spoke()

    # What the call looked like, without the words (those are personal data and are stored in the
    # transcript anyway): when the caller was heard, when words came back, and when speech was
    # heard but no words came. That last one is the sign of recognition failing.
    heard = {"speech_at": 0.0, "words_at": 0.0}

    @session.on("user_state_changed")
    def _log_user_state(event) -> None:
        log.info("caller %s -> %s", event.old_state, event.new_state)
        now = asyncio.get_running_loop().time()
        if event.new_state == "speaking":
            heard["speech_at"] = now
        elif event.old_state == "speaking" and event.new_state == "listening":
            asyncio.get_running_loop().call_later(2.0, _check_words, heard["speech_at"])

    def _check_words(speech_at: float) -> None:
        if heard["words_at"] < speech_at:
            log.warning("speech was heard but no words came back (recognition missed it)")

    @session.on("user_input_transcribed")
    def _log_words(event) -> None:
        heard["words_at"] = asyncio.get_running_loop().time()
        log.info(
            "words %s (%d characters, %s)",
            "final" if event.is_final else "partial",
            len(event.transcript),
            event.language,
        )

    @session.on("agent_state_changed")
    def _log_agent_state(event) -> None:
        log.info("assistant %s -> %s", event.old_state, event.new_state)

    async def _time_limit() -> None:
        await asyncio.sleep(settings.voice_max_call_s)
        say_and_hang_up(CALL_LINES[state.language]["time_limit"])

    limit = asyncio.create_task(_time_limit())

    @session.on("close")
    def _closed(_event) -> None:
        limit.cancel()
        closed.set()

    await session.start(agent=agent, room=ctx.room)
    await closed.wait()
    ctx.shutdown(reason="the call ended")  # leave the room: the caller sees the agent go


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
