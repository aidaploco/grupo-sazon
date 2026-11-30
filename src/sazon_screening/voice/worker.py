"""The voice worker: LiveKit takes the call, Deepgram hears and speaks, `handle_turn` decides.

    docker compose --profile voice up         # with the stack
    uv run --extra voice python -m sazon_screening.voice start      # natively

The page creates the conversation and asks the API for a token; joining the room dispatches this
worker with the conversation id. Each heard sentence goes through `Call.hear`, which is the same
`handle_turn` the text chat uses. LiveKit's own model slot is never used: the reply is produced by
overriding `llm_node`. A call keeps the language chosen on the page (docs/voice.md).
"""

import asyncio
import json
import logging
import os
from dataclasses import replace
from functools import lru_cache
from uuid import UUID

from livekit.agents import Agent, AgentServer, AgentSession, JobContext, JobProcess, cli, llm
from livekit.plugins import deepgram, silero

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import Lang, Market
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings, get_settings
from sazon_screening.voice.call import Call, SilenceWatch, unhandled_text
from sazon_screening.voice.spoken import CALL_LINES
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


@lru_cache
def _runtime() -> tuple[Settings, PgStore, Deps]:
    # A call keeps its language: a stray "Hello?" in a Spanish call must not turn the replies into
    # English. (One-round turns, most of the speed a caller feels, are how every turn runs.)
    settings = get_settings()
    store = PgStore(settings.database_url, max_size=4)
    return settings, store, replace(build_agent(settings, store).deps, keep_language=True)


class _NoModel(llm.LLM):
    """LiveKit will not answer a caller without a model in the session, though `llm_node` below
    produces every reply itself. This one is never asked anything."""

    def chat(self, *args, **kwargs):  # pragma: no cover
        raise RuntimeError("replies come from handle_turn, not from a LiveKit model")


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
    """The assistant on one call: what is heard goes to `handle_turn`, what it answers is spoken."""

    def __init__(self, call: Call, language: Lang, market: Market, key: str, opening: str | None):
        super().__init__(
            instructions="unused: every reply comes from handle_turn",
            # Pinned to the call's language. The place and platform names are given to recognition:
            # without them "Guadalajara" in an English call and "Glovo" in either were often missed.
            stt=deepgram.STT(
                model="nova-3",
                language=_STT[(language, market)],
                keyterms=KEYTERMS,
                api_key=key,
                mip_opt_out=True,  # Deepgram may not keep the audio to improve its models
            ),
            tts=deepgram.TTS(model=_TTS[language], api_key=key, mip_opt_out=True),
        )
        self.call, self.opening = call, opening
        self._tasks: list[asyncio.Task[None]] = []
        self._handled: set[str] = set()  # ids of what the caller said that has been answered

    def has_unanswered(self) -> bool:
        """The caller said something that no turn has answered (it was skipped: see llm_node)."""
        return bool(unhandled_text(self.chat_ctx.items, self._handled)[0])

    async def on_enter(self) -> None:
        if self.opening:
            self.session.say(self.opening, allow_interruptions=False)

    async def llm_node(self, chat_ctx, tools, model_settings):
        # Everything the caller said that has not been answered, not only the newest piece: an
        # answer given over the end of the assistant's own sentence completes while it is still
        # talking and is skipped by LiveKit, so it is picked up here with the next one.
        text, ids = unhandled_text(chat_ctx.items, self._handled)
        self._handled.update(ids)
        heard = await asyncio.to_thread(self.call.hear, text)
        if heard.text:
            if heard.done:
                self._tasks.append(asyncio.create_task(hang_up_after_speech(self.session)))
            yield heard.text


server = AgentServer()


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


# The name comes from the settings, as it does for the API that asks for this worker: reading the
# environment here missed a name set only in .env, and calls were then dispatched to nobody.
@server.rtc_session(agent_name=get_settings().voice_agent_name)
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
    language = record.language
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
    agent = Screener(
        call, language, record.market, settings.deepgram_api_key.get_secret_value(), call.opening()
    )
    closed = asyncio.Event()
    silence = SilenceWatch()
    tasks: list[asyncio.Task[None]] = []  # kept: a task nobody holds can be collected mid-way

    def say_recorded(text: str, line_id: str) -> None:
        """A guard's line: spoken, and in the transcript."""
        log.info("saying %s in %s", line_id, language)
        tasks.append(
            asyncio.create_task(
                asyncio.to_thread(store.record_spoken, conversation_id, text, line_id, language)
            )
        )
        session.say(text, allow_interruptions=False)

    ending: list[asyncio.Task[None]] = []  # one goodbye per call, whichever guard speaks first

    def say_and_hang_up(text: str, line_id: str) -> None:
        if ending:
            return
        say_recorded(text, line_id)
        ending.append(asyncio.create_task(hang_up_after_speech(session)))

    async def _second_chance() -> None:
        # LiveKit reports "away" once, not again while they stay quiet, so the second look is ours.
        await asyncio.sleep(settings.voice_silence_s + 3)  # +3: the question itself takes a moment
        if session.user_state == "away" and silence.quiet() == "hang_up":
            say_and_hang_up(CALL_LINES[language]["silent_goodbye"], "silent_goodbye")

    @session.on("user_state_changed")
    def _user_state(event) -> None:
        log.info("caller %s -> %s", event.old_state, event.new_state)
        if event.new_state == "away":
            if silence.quiet() == "ask":
                say_recorded(CALL_LINES[language]["still_there"], "still_there")
                tasks.append(asyncio.create_task(_second_chance()))
            else:
                say_and_hang_up(CALL_LINES[language]["silent_goodbye"], "silent_goodbye")
        elif event.new_state == "speaking":
            silence.spoke()
            heard["speech_at"] = asyncio.get_running_loop().time()
        elif event.old_state == "speaking" and event.new_state == "listening":
            # Words can arrive up to about two seconds after the speech ends.
            asyncio.get_running_loop().call_later(3.0, _check_words, heard["speech_at"])

    # What the call looked like, without the words (those are personal data and are stored in the
    # transcript anyway): when the caller was heard, and when speech was heard but no words came
    # back, which is the sign of recognition failing.
    heard = {"speech_at": 0.0, "words_at": 0.0}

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

    async def _answer_what_was_skipped() -> None:
        # An answer given over the assistant's sentence is skipped and waits for the next turn. If
        # it was the last thing the caller said, no next turn comes and nobody answers it. Once
        # the assistant has finished and the caller is quiet, answer it.
        await asyncio.sleep(0.8)
        if (
            session.agent_state == "listening"
            and session.user_state != "speaking"
            and agent.has_unanswered()
        ):
            log.info("answering what the caller said over the assistant")
            session.generate_reply(allow_interruptions=False)

    @session.on("agent_state_changed")
    def _agent_state(event) -> None:
        log.info("assistant %s -> %s", event.old_state, event.new_state)
        if event.new_state == "listening":
            tasks.append(asyncio.create_task(_answer_what_was_skipped()))

    async def _end_call() -> None:
        await session.aclose()

    @session.on("error")
    def _speech_failed(event) -> None:
        # LiveKit retries a failing speech service itself; this is the error it gives up on. The
        # reply is already saved, so the caller is not left waiting for an answer that cannot be
        # spoken: the call ends, the page goes back to the text box, and the transcript has it.
        if getattr(event.error, "recoverable", True):
            return
        log.error("speech failed for good (%s): ending the call", type(event.error).__name__)
        tasks.append(asyncio.create_task(_end_call()))

    async def _time_limit() -> None:
        await asyncio.sleep(settings.voice_max_call_s)
        say_and_hang_up(CALL_LINES[language]["time_limit"], "time_limit")

    limit = asyncio.create_task(_time_limit())

    @session.on("close")
    def _closed(_event) -> None:
        limit.cancel()
        closed.set()

    # record=False: LiveKit Cloud records a call's audio, transcript, traces and logs when the
    # project allows it, and the job request said it did (enable_recording). Nothing here wants it.
    await session.start(agent=agent, room=ctx.room, record=False)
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
