"""우클릭 메뉴와 팝업 제출 검사. 디스코드 응답만 가짜다."""

import json

import pytest
from nacl.signing import SigningKey

import logic
from app import Config, create_app
from conftest import (
    FakeClock,
    FakeResponse,
    FakeSession,
    GUILD_ID,
    make_channel,
    make_guild,
    member,
)
from handlers import modal
from logic import Target

KEY = SigningKey.generate()
THUMBS = {"emoji": {"id": None, "name": "👍"}, "count": 3}
CUSTOM = {"emoji": {"id": "777", "name": "lion"}, "count": 1}


def discord(path, params):
    """멤버 1~4번. 2번이 반응했고 3번과 4번은 역할 30을 가졌다."""
    if path == f"/guilds/{GUILD_ID}":
        return FakeResponse(200, make_guild())
    if path == f"/guilds/{GUILD_ID}/members":
        return FakeResponse(200, [member(1), member(2), member(3, [30]), member(4, [30])])
    if path == "/channels/500":
        return FakeResponse(200, make_channel())
    if path.startswith("/channels/500/messages/600/reactions/"):
        return FakeResponse(200, [{"id": "2"}] if params["type"] == 0 else [])
    return FakeResponse(404, {"code": 10008})


def send(payload, handler=discord):
    """서명한 요청을 앱에 보내고 (응답, 디스코드 호출 경로)를 돌려준다."""
    session = FakeSession(handler)
    config = Config(KEY.verify_key.encode().hex(), "test-token", GUILD_ID)
    client = create_app(config, session=session, clock=FakeClock()).test_client()
    body = json.dumps({"guild_id": GUILD_ID, **payload}).encode()
    headers = {
        "X-Signature-Ed25519": KEY.sign(b"1700000000" + body).signature.hex(),
        "X-Signature-Timestamp": "1700000000",
    }
    response = client.post("/interactions", data=body, headers=headers).get_json()
    return response, [call["path"] for call in session.calls]


def command(**message):
    return {
        "type": 2,
        "data": {
            "type": 3,
            "target_id": "600",
            "resolved": {"messages": {"600": {"id": "600", "channel_id": "500", **message}}},
        },
    }


def submit(emoji="👍", roles=(), users=(), everyone=False, custom_id="unreacted:500:600"):
    """디스코드 문서의 팝업 제출 예시와 같은 모양."""
    data = {
        "custom_id": custom_id,
        "components": [
            {
                "type": 18,
                "id": 1,
                "component": {"type": 3, "id": 2, "custom_id": "emoji", "values": [emoji]},
            },
            {
                "type": 18,
                "id": 3,
                "component": {
                    "type": 7,
                    "id": 4,
                    "custom_id": "target",
                    "values": [*roles, *users],
                },
            },
            {
                "type": 18,
                "id": 5,
                "component": {"type": 23, "id": 6, "custom_id": "everyone", "value": everyone},
            },
        ],
    }
    resolved = {}
    if roles:
        resolved["roles"] = {role_id: {"id": role_id} for role_id in roles}
    if users:
        resolved["users"] = {user_id: {"id": user_id} for user_id in users}
        resolved["members"] = {user_id: {"roles": []} for user_id in users}
    if resolved:
        data["resolved"] = resolved
    return {"type": 5, "data": data}


def fields(response):
    return {c["component"]["custom_id"]: c["component"] for c in response["data"]["components"]}


# 팝업 만들기


def test_command_opens_modal():
    response, calls = send(command(reactions=[THUMBS, CUSTOM]))

    assert response["type"] == 9
    assert response["data"]["custom_id"] == "unreacted:500:600"
    assert [c["type"] for c in response["data"]["components"]] == [18, 18, 18]
    assert fields(response)["emoji"]["options"] == [
        {"label": "👍", "value": "👍", "description": "반응 3개"},
        {"label": ":lion:", "value": "lion:777", "description": "반응 1개"},
    ]
    target = fields(response)["target"]
    assert (target["type"], target["required"], target["max_values"]) == (7, False, 25)
    assert fields(response)["everyone"]["type"] == 23
    assert calls == []


def test_modal_stays_within_discord_limits():
    emoji = {"id": "9" * 20, "name": "a" * 32}
    response = modal.build_modal("9" * 20, "9" * 20, [{"emoji": emoji, "count": 1}] * 30)

    data = response["data"]
    assert len(data["custom_id"]) <= 100
    assert len(data["title"]) <= 45
    for label in data["components"]:
        assert len(label["label"]) <= 45
        assert len(label.get("description", "")) <= 100
    options = fields(response)["emoji"]["options"]
    assert len(options) == 25
    assert all(len(text) <= 100 for option in options for text in option.values())


def test_deleted_custom_emoji_without_name():
    response = modal.build_modal(
        "500", "600", [{"emoji": {"id": "777", "name": None}, "count": 1}]
    )

    assert fields(response)["emoji"]["options"][0]["value"] == "_:777"


def test_missing_reactions_are_fetched():
    response, calls = send(
        command(), lambda path, params: FakeResponse(200, {"id": "600", "reactions": [THUMBS]})
    )

    assert response["type"] == 9
    assert calls == ["/channels/500/messages/600"]


def test_message_without_reactions():
    response, _ = send(command(), lambda path, params: FakeResponse(200, {"id": "600"}))

    assert response["type"] == 4
    assert response["data"]["content"] == modal.NO_REACTIONS_ON_MESSAGE


# 제출 값 읽기


@pytest.mark.parametrize(
    "choice, target",
    [
        ({"roles": ["30"]}, Target(role_ids=frozenset({"30"}))),
        ({"users": ["3"]}, Target(user_ids=frozenset({"3"}))),
        (
            {"roles": ["30"], "users": ["1", "2"]},
            Target(role_ids=frozenset({"30"}), user_ids=frozenset({"1", "2"})),
        ),
        ({"everyone": True}, Target(everyone=True)),
        ({"everyone": True, "roles": ["30"]}, Target(everyone=True)),
        ({}, Target()),
    ],
)
def test_read_submission(choice, target):
    assert modal.read_submission(submit("lion:777", **choice)["data"]) == ("lion:777", target)


@pytest.mark.parametrize(
    "custom_id", ["", "unreacted", "unreacted:500", "unreacted:500:x", "other:500:600",
                  "unreacted:500:600:1"]
)
def test_bad_custom_id(custom_id):
    assert modal.parse_modal_id(custom_id) is None
    response, calls = send(submit(everyone=True, custom_id=custom_id))
    assert response["data"]["content"] == logic.UNSUPPORTED
    assert calls == []


# 제출부터 결과까지


@pytest.mark.parametrize(
    "choice, summary, mentions",
    [
        ({"everyone": True}, "대상 4명 중 반응 1명, 미반응 3명", "<@1> <@3> <@4>"),
        ({"roles": ["30"]}, "대상 2명 중 반응 0명, 미반응 2명", "<@3> <@4>"),
        ({"roles": ["30"], "users": ["2"]}, "대상 3명 중 반응 1명, 미반응 2명", "<@3> <@4>"),
    ],
)
def test_submit_shows_result(choice, summary, mentions):
    response, _ = send(submit(**choice))

    assert response["type"] == 4
    assert response["data"]["flags"] == 64
    assert response["data"]["content"] == summary
    assert response["data"]["embeds"] == [{"description": mentions}]


def test_submit_uses_custom_emoji():
    _, calls = send(submit("lion:777", everyone=True))

    assert calls[0] == "/channels/500/messages/600/reactions/lion%3A777"


def test_submit_without_target():
    response, calls = send(submit())

    assert response["data"]["content"] == modal.NO_TARGET
    assert calls == []


def test_message_deleted_before_submit():
    response, _ = send(submit(everyone=True, custom_id="unreacted:500:601"))

    assert response["data"]["content"] == logic.NOT_FOUND
