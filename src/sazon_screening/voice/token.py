"""The token a browser needs to join one call. The API mints it; the key and secret stay here."""

import asyncio
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from livekit import api

from sazon_screening.settings import Settings

log = logging.getLogger("sazon.voice")


class VoiceNotConfigured(RuntimeError):
    """The LiveKit keys are not set, so there is no call to offer."""


@dataclass(frozen=True)
class CallToken:
    url: str
    room: str
    token: str


def voice_configured(settings: Settings) -> bool:
    """A call can be offered and answered: the LiveKit keys to join the room and take the call, and
    Deepgram to hear and speak. The page's call button and the worker both go by this one rule."""
    return bool(
        settings.livekit_url
        and settings.livekit_api_key
        and settings.livekit_api_secret
        and settings.deepgram_api_key
        and settings.livekit_api_key.get_secret_value()
        and settings.livekit_api_secret.get_secret_value()
        and settings.deepgram_api_key.get_secret_value().strip()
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


async def _rooms_with_people(settings: Settings, prefix: str) -> bool:
    assert settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret
    async with api.LiveKitAPI(
        settings.livekit_url,
        settings.livekit_api_key.get_secret_value(),
        settings.livekit_api_secret.get_secret_value(),
    ) as lk:
        rooms = await lk.room.list_rooms(api.ListRoomsRequest())
    return any(r.name.startswith(prefix) and r.num_participants > 0 for r in rooms.rooms)


def call_in_progress(settings: Settings, conversation_id: UUID) -> bool:
    """Is someone already on a call about this conversation? One at a time: two calls would each
    run turns and hear different halves of the answers. If LiveKit cannot be asked, the answer is
    no: the daily cap and the call length still bound what a mistake can cost."""
    prefix = f"call-{str(conversation_id)[:8]}-"
    try:
        return asyncio.run(_rooms_with_people(settings, prefix))
    except Exception:  # noqa: BLE001
        log.warning("could not ask LiveKit whether a call is open; allowing the new one")
        return False
