"""The call token: what the browser gets, and what it must never get."""

from uuid import uuid4

import jwt
import pytest
from livekit import api

from sazon_screening.settings import Settings
from sazon_screening.voice.token import (
    VoiceNotConfigured,
    mint_call_token,
    voice_configured,
    voice_worker_ready,
)

KEY, SECRET = "APIkey123", "s3cret-value-that-must-stay-here-0123456789"


def settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql://x/y",
        "livekit_url": "wss://example.livekit.cloud",
        "livekit_api_key": KEY,
        "livekit_api_secret": SECRET,
        "voice_agent_name": "sazon-test",
        "voice_token_ttl_s": 600,
    }
    return Settings(**(values | overrides))  # type: ignore[arg-type]


def test_the_token_joins_one_room_and_dispatches_the_worker_with_the_conversation():
    cid = uuid4()
    call = mint_call_token(settings(), cid)
    claims = api.TokenVerifier(KEY, SECRET).verify(call.token)
    assert claims.video is not None and claims.video.room == call.room
    assert claims.video.room_join and claims.video.can_publish
    assert not claims.video.can_publish_data
    assert claims.room_config is not None
    (dispatch,) = claims.room_config.agents
    assert dispatch.agent_name == "sazon-test"
    assert str(cid) in dispatch.metadata
    assert call.url == "wss://example.livekit.cloud"


def test_each_call_gets_its_own_room():
    cid = uuid4()
    assert mint_call_token(settings(), cid).room != mint_call_token(settings(), cid).room


def test_the_secret_is_never_in_what_the_browser_receives():
    call = mint_call_token(settings(), uuid4())
    assert SECRET not in call.token and SECRET not in call.room and SECRET not in call.url


def test_the_token_is_short_lived():
    call = mint_call_token(settings(), uuid4())
    claims = jwt.decode(call.token, SECRET, algorithms=["HS256"])
    assert claims["exp"] - claims["nbf"] == 600 and claims["sub"] == "candidate"


@pytest.mark.parametrize(
    "missing",
    [
        {"livekit_url": None},
        {"livekit_api_key": None},
        {"livekit_api_secret": None},
        {"livekit_api_key": ""},
    ],
)
def test_without_the_keys_there_is_no_call(missing):
    assert not voice_configured(settings(**missing))
    with pytest.raises(VoiceNotConfigured):
        mint_call_token(settings(**missing), uuid4())


def test_the_worker_starts_only_with_all_four_keys():
    assert voice_worker_ready(settings(deepgram_api_key="dg-key"))
    assert not voice_worker_ready(settings(deepgram_api_key=None))  # None beats a real .env key
    assert not voice_worker_ready(settings(deepgram_api_key="  "))
    assert not voice_worker_ready(settings(deepgram_api_key="dg-key", livekit_url=None))
    assert not voice_worker_ready(settings(deepgram_api_key="dg-key", livekit_api_secret=""))
