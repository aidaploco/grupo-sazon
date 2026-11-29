"""The token a browser needs to join one call. The API mints it; the key and secret stay here."""

import json
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from livekit import api

from sazon_screening.settings import Settings


class VoiceNotConfigured(RuntimeError):
    """The LiveKit keys are not set, so there is no call to offer."""


@dataclass(frozen=True)
class CallToken:
    url: str
    room: str
    token: str


def voice_configured(settings: Settings) -> bool:
    return bool(
        settings.livekit_url
        and settings.livekit_api_key
        and settings.livekit_api_secret
        and settings.livekit_api_key.get_secret_value()
        and settings.livekit_api_secret.get_secret_value()
    )


def mint_call_token(settings: Settings, conversation_id: UUID) -> CallToken:
    """A short-lived token for one caller in a fresh room.

    Joining the room dispatches the voice worker, and the dispatch carries the conversation id, so
    the worker never creates a conversation of its own: the page did, with its language and market.
    """
    if (
        not voice_configured(settings)
        or settings.livekit_url is None
        or settings.livekit_api_key is None
        or settings.livekit_api_secret is None
    ):
        raise VoiceNotConfigured("LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET are not set")
    room = f"call-{str(conversation_id)[:8]}-{secrets.token_hex(3)}"
    dispatch = api.RoomAgentDispatch(
        agent_name=settings.voice_agent_name,
        metadata=json.dumps({"conversation_id": str(conversation_id)}),
    )
    token = (
        api.AccessToken(
            settings.livekit_api_key.get_secret_value(),
            settings.livekit_api_secret.get_secret_value(),
        )
        .with_identity("candidate")
        .with_ttl(timedelta(seconds=settings.voice_token_ttl_s))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=False,
            )
        )
        .with_room_config(api.RoomConfiguration(agents=[dispatch]))
        .to_jwt()
    )
    return CallToken(settings.livekit_url, room, token)
