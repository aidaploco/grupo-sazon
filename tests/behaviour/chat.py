"""A tiny driver: one conversation, scripted model reads, stored state to inspect."""

from typing import LiteralString

import psycopg

from sazon_screening.core.models import Confidence, Field, Lang
from sazon_screening.core.turn import Deps, TurnResult, begin, handle_turn
from tests.fakes import FakeClock, ScriptedLLM, update


class Chat:
    def __init__(self, store, database_url: str, market="es") -> None:
        self.store = store
        self.url = database_url
        self.llm = ScriptedLLM()
        self.clock = FakeClock()
        self.deps = Deps(store, self.llm, self.clock)
        self.id = store.create_conversation(channel="console", market=market).id
        self._n = 0
        self.opening = begin(self.deps, self.id).reply

    def say(
        self,
        text: str,
        reads: list[tuple[Field, str]] | None = None,
        *,
        language: Lang = "es",
        confidence: Confidence = "high",
        message_id: str | None = None,
    ) -> TurnResult:
        """`reads` is what the scripted model extracts; None means no extraction is expected."""
        if reads is not None:
            self.llm.updates.append(update(*reads, language=language, confidence=confidence))
        self._n += 1
        result = handle_turn(self.deps, self.id, text, message_id or f"m{self._n}")
        assert not self.llm.unexpected, self.llm.unexpected
        return result

    @property
    def record(self):
        return self.store.get_conversation(self.id)

    def rows(self, sql: LiteralString):
        with psycopg.connect(self.url) as conn:
            return conn.execute(sql, (self.id,)).fetchall()

    def values(self) -> dict[Field, object]:
        return {f: v.value for f, v in self.record.fields.items()}
