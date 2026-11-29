"""One call, without any audio: what the worker does with each thing the caller says.

Kept apart from LiveKit so it can be tested with the same fakes as the text chat. The rule it
carries: `handle_turn` runs exactly once per heard utterance, under a key that comes from what the
database already holds, so a retry dedupes instead of committing twice.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import Lang
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.turn import Deps, handle_turn
from sazon_screening.voice.spoken import spoken_readback

CHANNEL = "voice"

# Lines the worker says about the call itself, not about the application. They are kept in the
# transcript, but they are not "where we left off" when a call is picked up again.
CALL_LINE_IDS = frozenset({"still_there", "silent_goodbye", "time_limit"})


@dataclass(frozen=True)
class Heard:
    """What to say back. `text` is None when there is nothing to say (silence, or a duplicate)."""

    text: str | None
    line_id: str | None = None
    done: bool = False  # the conversation has ended: say this, then hang up


def unhandled_text(items: Iterable[Any], handled: set[str]) -> tuple[str, list[str]]:
    """What the caller said that no turn has answered yet, oldest first, and those messages' ids.

    A caller who answers over the end of the assistant's own sentence completes a turn while it is
    still talking, and LiveKit skips the reply to that turn but keeps the words. They are not
    reliably next to the assistant's last message (its own message is added when it finishes
    speaking, after the skipped words), so what has been answered is tracked by message id instead.
    """
    said: list[str] = []
    ids: list[str] = []
    for item in items:
        if getattr(item, "role", None) != "user":
            continue
        item_id = str(getattr(item, "id", None) or id(item))
        if item_id in handled:
            continue
        ids.append(item_id)
        text = (getattr(item, "text_content", None) or "").strip()
        if text:
            said.append(text)
    return " ".join(said), ids


class Call:
    def __init__(self, deps: Deps, store: PgStore, conversation_id: UUID) -> None:
        self.deps, self.store, self.conversation_id = deps, store, conversation_id

    def finished(self) -> bool:
        return self.deps.store.get_conversation(self.conversation_id).state in TERMINAL

    def opening(self) -> str | None:
        """What to say first: the opening on a new call, or the last question when a call picks a
        conversation up again. The call's own lines ("are you still there?") do not count, and a
        read-back is spoken as sentences, as it is on a call."""
        messages = [
            m for m in self.store.all_messages(self.conversation_id) if m.direction == "out"
        ]
        for message in reversed(messages):
            if message.line_id in CALL_LINE_IDS:
                continue
            if message.line_id == "readback":
                record = self.store.get_conversation(self.conversation_id)
                return spoken_readback(record.fields, record.language, record.market)
            return message.body
        return None

    def record_spoken(self, text: str, line_id: str, language: Lang) -> None:
        self.store.record_spoken(self.conversation_id, text, line_id, language)

    def hear(self, text: str) -> Heard:
        text = text.strip()
        if not text:
            return Heard(None)
        heard = sum(1 for m in self.store.all_messages(self.conversation_id) if m.direction == "in")
        result = handle_turn(
            self.deps,
            self.conversation_id,
            text,
            f"{self.conversation_id}:voice:{heard + 1}",
            channel=CHANNEL,
        )
        if result.reply is None:
            return Heard(None)
        reply = result.reply
        if result.line_id == "readback":
            # The page keeps the written read-back; the caller hears it as sentences.
            record = self.store.get_conversation(self.conversation_id)
            reply = spoken_readback(record.fields, record.language, record.market)
        return Heard(reply, result.line_id, result.state in TERMINAL)


class SilenceWatch:
    """What to do each time the caller has been quiet for a while: ask once, then say goodbye.

    Speaking in between starts it over, so a person who answers "I'm here" is not one step from
    being hung up on.
    """

    def __init__(self) -> None:
        self._asked = False

    def quiet(self) -> str:
        """ "ask" the first time, "hang_up" if they were already asked and still said nothing."""
        if self._asked:
            return "hang_up"
        self._asked = True
        return "ask"

    def spoke(self) -> None:
        self._asked = False
