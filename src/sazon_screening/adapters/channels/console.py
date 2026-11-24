"""The console channel: a person types, the agent answers on stdout."""

from uuid import UUID


class ConsoleChannel:
    name = "console"

    def send(self, conversation_id: UUID, text: str) -> None:
        print(f"\nAgente: {text}\n")
