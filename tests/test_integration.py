"""app → logic → discord_api를 이어서 검사한다. 디스코드 응답만 가짜다."""

import json

from nacl.signing import SigningKey

import logic
from app import Config, create_app
from conftest import (
    FakeClock,
    FakeResponse,
    FakeSession,
    GUILD_ID,
    VIEW,
    make_channel,
    make_guild,
    member,
    overwrite,
)
from handlers import slash

KEY = SigningKey.generate()


def discord(path, params):
    """멤버 4명과 봇 1명. 3번은 채널을 볼 수 없고, 2번(일반)과 4번(슈퍼)이 반응했다."""
    if path == f"/guilds/{GUILD_ID}":
        return FakeResponse(200, make_guild())
    if path == f"/guilds/{GUILD_ID}/members":
        return FakeResponse(
            200,
            [member(1), member(2), member(3), member(4), member(5), member(9, bot=True)],
        )
    if path == "/channels/500":
        return FakeResponse(200, make_channel([overwrite(3, deny=VIEW, kind=1)]))
    if path.startswith("/channels/500/messages/600/reactions/"):
        return FakeResponse(200, [{"id": "2"}] if params["type"] == 0 else [{"id": "4"}])
    return FakeResponse(404, {"code": 10003})


def run(session, emoji="👍"):
    def handle(interaction, api):
        result = logic.find_unreacted(api, "500", "600", emoji, logic.Target(everyone=True))
        return logic.build_result(result)

    config = Config(KEY.verify_key.encode().hex(), "test-token", GUILD_ID)
    client = create_app(config, session=session, clock=FakeClock()).test_client()
    body = json.dumps({"type": 2, "guild_id": GUILD_ID, "data": {"type": 1}}).encode()
    headers = {
        "X-Signature-Ed25519": KEY.sign(b"1700000000" + body).signature.hex(),
        "X-Signature-Timestamp": "1700000000",
    }
    original, slash.handle = slash.handle, handle
    try:
        return client.post("/interactions", data=body, headers=headers).get_json()
    finally:
        slash.handle = original


def test_full_flow():
    session = FakeSession(discord)

    response = run(session)

    assert response == {
        "type": 4,
        "data": {
            "content": "대상 4명 중 반응 2명, 미반응 2명 (채널을 볼 수 없는 1명 제외)",
            "embeds": [{"description": "<@1> <@5>"}],
            "flags": 64,
            "allowed_mentions": {"parse": []},
        },
    }
    # 반응 2번(일반, 슈퍼), 채널, 서버, 멤버
    assert len(session.calls) == 5


def test_no_reactions_uses_two_calls():
    session = FakeSession(
        lambda path, params: FakeResponse(200, []) if "reactions" in path else discord(path, params)
    )

    response = run(session)

    assert response["data"]["content"] == logic.NO_REACTIONS
    assert len(session.calls) == 2


def test_rate_limit_becomes_try_later():
    session = FakeSession(lambda path, params: FakeResponse(429, {"retry_after": 3}))

    response = run(session)

    assert response["data"]["content"] == logic.TRY_LATER
    assert len(session.calls) == 1
