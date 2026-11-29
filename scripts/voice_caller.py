"""A scripted caller who speaks real audio into a real call, with nobody at a microphone.

It does what the page's "Start a call" button does: creates a conversation through the API, asks
for a token, joins the room and speaks. The lines are synthesised with macOS `say`, so the caller's
side is free; a run costs what the agent's side costs (Deepgram speech and the models).

    scripts/voice_dev.sh start                                    # a dev API and worker (sazon_dev)
    uv run --extra voice python scripts/voice_caller.py           # the default happy path
    uv run --extra voice python scripts/voice_caller.py --language es "sí" "sí tengo carnet" ...

Prints each line's wait (the end of the caller's speech until the agent starts to answer) and the
conversation as the recruiter would see it.
"""

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
import wave
from pathlib import Path

import aiohttp
from livekit import rtc

SAMPLE_RATE = 24000
FRAME = SAMPLE_RATE // 50  # 20 ms of samples
SILENCE = b"\x00\x00" * FRAME

TRACE = "--trace" in sys.argv
if TRACE:
    sys.argv.remove("--trace")

DEFAULT_LINES = {
    "en": [
        "Yes, go ahead.",
        "Yes, I do.",
        "I live in {city}.",
        "Full time.",
        "Evenings.",
        "About two years.",
        "Uber Eats.",
        "Next Monday.",
        "Yes, that's right.",
        "My name is Priya Nair.",
        "Yes, that's all correct.",
    ],
    "es": [
        "Sí, adelante.",
        "Sí, tengo carnet.",
        "Vivo en {city}.",
        "Tiempo completo.",
        "Por la noche.",
        "Unos dos años.",
        "Glovo.",
        "El lunes.",
        "Sí, correcto.",
        "Me llamo Marta Gil.",
        "Sí, todo correcto.",
    ],
}
SAY_VOICE = {"en": "Samantha", "es": "Paulina"}


async def synthesise(text: str, language: str) -> bytes:
    # A line can start with "es:" or "en:" to be spoken in that language whatever the call is in,
    # which is how a caller who changes language mid-call is played.
    if text[:3] in ("es:", "en:"):
        language, text = text[:2], text[3:].lstrip()
    if sys.platform != "darwin" or not shutil.which("say"):
        raise SystemExit("this caller speaks with macOS `say`; run it on a Mac")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "line.wav"
        process = await asyncio.create_subprocess_exec(
            "say", "-v", SAY_VOICE[language], "-o", str(path),
            "--file-format=WAVE", f"--data-format=LEI16@{SAMPLE_RATE}", text,
        )  # fmt: skip
        await process.wait()
        with wave.open(str(path)) as audio:
            return audio.readframes(audio.getnframes())


async def microphone(source: rtc.AudioSource, speech: asyncio.Queue[bytes]) -> None:
    """Feed the track continuously: queued speech when there is some, silence otherwise."""
    pending = b""
    while True:
        while not speech.empty():
            pending += speech.get_nowait()
        chunk, pending = pending[: len(SILENCE)], pending[len(SILENCE) :]
        chunk = chunk.ljust(len(SILENCE), b"\x00") if chunk else SILENCE
        await source.capture_frame(rtc.AudioFrame(chunk, SAMPLE_RATE, 1, FRAME))


class AgentWatch:
    """Follows the agent's published state: listening, thinking or speaking."""

    def __init__(self, room: rtc.Room) -> None:
        self.room = room

    def state(self) -> str | None:
        for participant in self.room.remote_participants.values():
            if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:
                return participant.attributes.get("lk.agent.state")
        return None

    async def next_turn(self, timeout: float = 40.0) -> float | None:
        """Wait for the agent to speak and go quiet. Seconds until it began, None if it left."""
        began = time.monotonic()
        started_after = quiet_since = None
        last = None
        while time.monotonic() - began < timeout:
            if not self.room.isconnected():
                return started_after
            state = self.state()
            if TRACE and state != last:
                print(f"  [{time.monotonic() - began:5.1f}s] agent {state}", flush=True)
                last = state
            if state is None and started_after is not None:
                return started_after  # the agent hung up after its closing
            if state == "speaking":
                started_after = started_after or time.monotonic() - began
                quiet_since = None
            elif started_after is not None and state == "listening":
                quiet_since = quiet_since or time.monotonic()
                if time.monotonic() - quiet_since > 1.0:
                    return started_after
            await asyncio.sleep(0.05)
        raise TimeoutError(f"the agent did not finish a turn within {timeout:.0f}s")


async def main(args: argparse.Namespace) -> int:
    city = {"es": "Madrid", "mx": "Guadalajara"}[args.market]  # a city of the chat's own market
    lines = args.lines or [line.format(city=city) for line in DEFAULT_LINES[args.language]]
    async with aiohttp.ClientSession() as http:
        async with http.post(
            f"{args.api}/api/conversations",
            json={"market": args.market, "language": args.language},
        ) as response:
            response.raise_for_status()
            conversation = (await response.json())["id"]
        async with http.post(f"{args.api}/api/conversations/{conversation}/voice") as response:
            if response.status == 503:
                raise SystemExit("voice is not set up on the server (LiveKit keys in .env?)")
            response.raise_for_status()
            call = await response.json()

        room = rtc.Room()
        await room.connect(call["url"], call["token"])
        source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=100)  # shallow: no added delay
        track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
        await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        speech: asyncio.Queue[bytes] = asyncio.Queue()
        mic = asyncio.create_task(microphone(source, speech))
        watch, waits = AgentWatch(room), []
        try:
            await watch.next_turn()  # the opening
            if args.silent:
                # Say nothing: what does the agent do about a caller who has gone quiet?
                began, last = time.monotonic(), None
                while time.monotonic() - began < args.silent and room.isconnected():
                    state = watch.state()
                    if state != last:
                        print(f"  [{time.monotonic() - began:5.1f}s] agent {state}", flush=True)
                        last = state
                    await asyncio.sleep(0.1)
                print("the agent hung up" if watch.state() is None else "the agent is still there")
                args.lines = []
                lines = []
            for line in lines:
                if not room.isconnected():
                    break
                audio = await synthesise(line, args.language)
                speech.put_nowait(audio)
                await asyncio.sleep(len(audio) / (2 * SAMPLE_RATE))  # while it is spoken
                wait = await watch.next_turn()
                if wait is not None:
                    waits.append(round(wait, 2))
            # After the last line: does the agent hang up by itself once the conversation closed?
            for _ in range(200):
                if watch.state() is None or not room.isconnected():
                    break
                await asyncio.sleep(0.1)
            left = watch.state() is None
        finally:
            mic.cancel()
            if room.isconnected():
                await room.disconnect()

        print("reply waits (s):", json.dumps(waits))
        async with http.get(f"{args.api}/api/conversations/{conversation}") as response:
            state = await response.json()
    if state["done"]:
        print(
            "the agent hung up after the closing"
            if left
            else "the agent did NOT hang up after the closing"
        )
    print(f"conversation {state['id']}: {state['state']}")
    for message in state["messages"]:
        print(f"  {'AGENT' if message['role'] == 'agent' else 'CALLER'}: {message['text'][:160]}")
    return 0 if state["done"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("lines", nargs="*", help="what the caller says, in order")
    parser.add_argument("--silent", type=float, default=0, help="say nothing for this many seconds")
    parser.add_argument("--language", choices=["en", "es"], default="en")
    parser.add_argument("--market", choices=["es", "mx"], default="es")
    parser.add_argument(
        "--api",
        default="http://127.0.0.1:8001",
        help="the dev API (8000 is the stack's, sazon_prod)",
    )
    sys.exit(asyncio.run(main(parser.parse_args())))
