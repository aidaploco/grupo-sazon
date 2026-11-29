"""One call, without any audio: what the worker does with each thing the caller says.

Kept apart from LiveKit so it can be tested with the same fakes as the text chat. The rule it
carries: `handle_turn` runs exactly once per heard utterance, under a key that comes from what the
database already holds, so a retry dedupes instead of committing twice.
"""

from dataclasses import dataclass
from uuid import UUID

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.turn import Deps, handle_turn
from sazon_screening.voice.spoken import spoken_readback

CHANNEL = "voice"


@dataclass(frozen=True)
class Heard:
    """What to say back. `text` is None when there is nothing to say (silence, or a duplicate)."""

    text: str | None
    line_id: str | None = None
    done: bool = False  # the conversation has ended: say this, then hang up


class Call:
    def __init__(self, deps: Deps, store: PgStore, conversation_id: UUID) -> None:
        self.deps, self.store, self.conversation_id = deps, store, conversation_id

    def finished(self) -> bool:
        return self.deps.store.get_conversation(self.conversation_id).state in TERMINAL

    def opening(self) -> str | None:
        """The last thing the assistant said: the opening on a new call, or where we left off."""
        said = [
            m.body for m in self.store.all_messages(self.conversation_id) if m.direction == "out"
        ]
        return said[-1] if said else None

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
