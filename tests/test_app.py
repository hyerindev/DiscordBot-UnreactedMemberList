import json

import pytest
from nacl.signing import SigningKey

import app as app_module
import logic
from app import Config, create_app, verify_signature
from conftest import FakeResponse, FakeSession, GUILD_ID
from discord_api import (
    ConfigError,
    DiscordAPI,
    DiscordError,
    Forbidden,
    NotFound,
    RateLimited,
    Unavailable,
)
from handlers import modal, slash

SIGNING_KEY = SigningKey.generate()
PUBLIC_KEY = SIGNING_KEY.verify_key.encode().hex()
TIMESTAMP = "1700000000"


def sign(body: bytes, timestamp=TIMESTAMP, key=SIGNING_KEY) -> str:
    return key.sign(timestamp.encode() + body).signature.hex()


@pytest.fixture
def session():
    return FakeSession(lambda path, params: FakeResponse(200, {}))


@pytest.fixture
def client(session, clock):
    config = Config(public_key=PUBLIC_KEY, bot_token="test-token", guild_id=GUILD_ID)
    return create_app(config, session=session, clock=clock).test_client()


def post(client, payload, headers=None):
    body = json.dumps(payload).encode()
    if headers is None:
        headers = {"X-Signature-Ed25519": sign(body), "X-Signature-Timestamp": TIMESTAMP}
    return client.post("/interactions", data=body, headers=headers)


def interaction(kind, command_type=None, guild_id=GUILD_ID):
    payload = {"type": kind, "guild_id": guild_id}
    if command_type:
        payload["data"] = {"type": command_type}
    return payload


def content(response):
    assert response.status_code == 200
    body = response.get_json()
    assert body["type"] == 4
    assert body["data"]["flags"] == 64
    return body["data"]["content"]


# 서명 검증


def test_valid_signature():
    body = b'{"type":1}'

    assert verify_signature(PUBLIC_KEY, sign(body), TIMESTAMP, body)


@pytest.mark.parametrize(
    "signature, timestamp, body",
    [
        (sign(b'{"type":1}'), TIMESTAMP, b'{"type":2}'),  # 바뀐 본문
        (sign(b'{"type":1}'), "1700000001", b'{"type":1}'),  # 바뀐 타임스탬프
        (sign(b'{"type":1}', key=SigningKey.generate()), TIMESTAMP, b'{"type":1}'),  # 다른 키
        (None, TIMESTAMP, b'{"type":1}'),  # 헤더 없음
        (sign(b'{"type":1}'), None, b'{"type":1}'),
        ("", TIMESTAMP, b'{"type":1}'),
        ("zz" * 64, TIMESTAMP, b'{"type":1}'),  # 16진수가 아님
        ("abcd", TIMESTAMP, b'{"type":1}'),  # 길이가 틀림
        ("abc", TIMESTAMP, b'{"type":1}'),
    ],
)
def test_invalid_signature(signature, timestamp, body):
    assert not verify_signature(PUBLIC_KEY, signature, timestamp, body)


def test_ping_gets_pong(client):
    response = post(client, {"type": 1})

    assert response.status_code == 200
    assert response.content_type == "application/json"
    assert response.get_json() == {"type": 1}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Signature-Ed25519": "00" * 64, "X-Signature-Timestamp": TIMESTAMP},
        {"X-Signature-Ed25519": "not-hex", "X-Signature-Timestamp": TIMESTAMP},
        {"X-Signature-Ed25519": sign(b"other"), "X-Signature-Timestamp": TIMESTAMP},
    ],
)
def test_bad_signature_gets_401(client, headers):
    assert post(client, {"type": 1}, headers).status_code == 401


def test_signed_but_invalid_json_gets_400(client):
    body = b"not json"
    headers = {"X-Signature-Ed25519": sign(body), "X-Signature-Timestamp": TIMESTAMP}

    assert client.post("/interactions", data=body, headers=headers).status_code == 400


def test_only_post_is_allowed(client):
    assert client.get("/interactions").status_code == 405


# 분기


@pytest.mark.parametrize(
    "payload, expected",
    [
        (interaction(2, 1), "slash"),
        (interaction(2, 3), "command"),
        (interaction(5), "submit"),
    ],
)
def test_dispatch(client, monkeypatch, payload, expected):
    monkeypatch.setattr(slash, "handle", lambda i, api: logic.build_notice("slash"))
    monkeypatch.setattr(modal, "handle_command", lambda i, api: logic.build_notice("command"))
    monkeypatch.setattr(modal, "handle_submit", lambda i, api: logic.build_notice("submit"))

    assert content(post(client, payload)) == expected


@pytest.mark.parametrize("payload", [interaction(2, 1), interaction(2, 3), interaction(5)])
def test_handlers_answer_not_ready(client, payload):
    assert content(post(client, payload)) == logic.NOT_READY


@pytest.mark.parametrize("payload", [interaction(2, 2), interaction(3), interaction(2)])
def test_unsupported_interaction(client, payload):
    assert content(post(client, payload)) == logic.UNSUPPORTED


def test_other_guild_is_refused(client, monkeypatch):
    monkeypatch.setattr(slash, "handle", lambda i, api: logic.build_notice("slash"))

    assert content(post(client, interaction(2, 1, guild_id="999"))) == logic.WRONG_GUILD


def test_handler_gets_api_with_deadline(client, monkeypatch, session, clock):
    """핸들러는 요청 시각 + 2.5초를 마감으로 하는 DiscordAPI를 받는다."""
    seen = {}

    def handle(i, api):
        seen["interaction"] = i
        assert isinstance(api, DiscordAPI)
        assert api.guild_id == GUILD_ID
        clock.now += 1.0
        api.get_channel("500")
        clock.now += 1.5
        api.get_channel("500")  # 2.5초가 지나 호출하지 않는다
        raise AssertionError("마감을 넘겼는데 호출됨")

    clock.now = 10.0
    monkeypatch.setattr(slash, "handle", handle)

    assert content(post(client, interaction(2, 1))) == logic.TRY_LATER
    assert seen["interaction"]["type"] == 2
    assert len(session.calls) == 1
    assert session.calls[0]["timeout"] == pytest.approx(1.5)


# 오류를 안내로 바꾸기


@pytest.mark.parametrize(
    "error, text",
    [
        (NotFound("x"), logic.NOT_FOUND),
        (Forbidden("x"), logic.BOT_FORBIDDEN),
        (ConfigError("x"), logic.BOT_CONFIG),
        (RateLimited("x"), logic.TRY_LATER),
        (Unavailable("x"), logic.TRY_LATER),
        (DiscordError("x"), logic.UNEXPECTED),
        (KeyError("x"), logic.UNEXPECTED),
    ],
)
def test_errors_become_notices(client, monkeypatch, error, text):
    def handle(i, api):
        raise error

    monkeypatch.setattr(slash, "handle", handle)
    monkeypatch.setattr(modal, "handle_submit", handle)

    assert content(post(client, interaction(2, 1))) == text
    assert content(post(client, interaction(5))) == text


def test_token_is_not_logged(client, monkeypatch, caplog):
    def handle(i, api):
        api.get_channel("500")
        raise RuntimeError("boom")

    monkeypatch.setattr(slash, "handle", handle)

    with caplog.at_level("DEBUG"):
        post(client, interaction(2, 1))

    assert "test-token" not in caplog.text


# 설정


def test_load_config_reports_missing_variables(monkeypatch):
    monkeypatch.setattr(app_module, "load_dotenv", lambda path: None)
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    monkeypatch.setenv("DISCORD_GUILD_ID", "")

    with pytest.raises(RuntimeError) as raised:
        app_module.load_config()

    assert "DISCORD_BOT_TOKEN" in str(raised.value)
    assert "DISCORD_GUILD_ID" in str(raised.value)
    assert "DISCORD_PUBLIC_KEY" not in str(raised.value)


def test_load_config(monkeypatch):
    monkeypatch.setattr(app_module, "load_dotenv", lambda path: None)
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", "aa")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "bb")
    monkeypatch.setenv("DISCORD_GUILD_ID", "cc")

    assert app_module.load_config() == Config(public_key="aa", bot_token="bb", guild_id="cc")


@pytest.mark.parametrize("public_key", ["", "not-hex", "abcd"])
def test_create_app_rejects_bad_public_key(public_key):
    config = Config(public_key=public_key, bot_token="test-token", guild_id=GUILD_ID)

    with pytest.raises(RuntimeError, match="DISCORD_PUBLIC_KEY"):
        create_app(config)
