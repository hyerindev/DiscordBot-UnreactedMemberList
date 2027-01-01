"""/미반응: 입력 해석과 처리 흐름. 디스코드 응답만 가짜다."""

from urllib.parse import unquote

import pytest

import logic
from app import RESPONSE_BUDGET, dispatch
from conftest import (
    FakeResponse,
    FakeSession,
    GUILD_ID,
    VIEW,
    make_channel,
    make_guild,
    member,
    overwrite,
)
from discord_api import DiscordAPI, Forbidden, NotFound, RateLimited, Unavailable
from handlers import slash
from logic import Target

LINK = f"https://discord.com/channels/{GUILD_ID}/500/600"
THUMBS = {"id": None, "name": "👍"}
HEART = {"id": None, "name": "❤️"}
CUSTOM = {"id": "777", "name": "확인"}


# 링크


@pytest.mark.parametrize(
    "text",
    [
        LINK,
        f"  {LINK}\n",
        f"{LINK}/",
        LINK.replace("discord.com", "ptb.discord.com"),
        LINK.replace("discord.com", "canary.discord.com"),
        LINK.replace("discord.com", "discordapp.com"),
    ],
)
def test_parse_link(text):
    assert slash.parse_link(text, GUILD_ID) == ("500", "600")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "안녕",
        "600",
        f"https://discord.com/channels/{GUILD_ID}/500",  # 채널 링크
        f"https://discord.com/channels/{GUILD_ID}/500/abc",
        "https://discord.com/channels/999/500/600",  # 다른 서버
        "https://discord.com/channels/@me/500/600",  # DM
        f"https://discord.com.evil.com/channels/{GUILD_ID}/500/600",
        f"https://example.com/channels/{GUILD_ID}/500/600",
        f"{LINK} {LINK}",
        f"{LINK}/../700",
    ],
)
def test_parse_link_rejects(text):
    assert slash.parse_link(text, GUILD_ID) is None


# 대상


def target(everyone=False, roles=(), users=()):
    return Target(everyone, frozenset(roles), frozenset(users))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("@everyone", target(everyone=True)),
        ("<@&10>", target(roles=["10"])),
        ("<@1>", target(users=["1"])),
        ("<@!1>", target(users=["1"])),  # 예전 유저 멘션 형식
        ("<@&10> <@&11> <@1>", target(roles=["10", "11"], users=["1"])),
        ("<@&10><@1>,<@2>", target(roles=["10"], users=["1", "2"])),  # 띄어쓰기 없음
        ("<@1> <@1>", target(users=["1"])),
        ("@everyone <@&10> <@1>", target(True, ["10"], ["1"])),
        ("운영진은 <@&10>", target(roles=["10"])),
    ],
)
def test_parse_target(text, expected):
    assert slash.parse_target(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "@운영진", "everyone", "<#500>", "<:a:777>", "<@>"])
def test_parse_target_without_mention(text):
    assert slash.parse_target(text) is None


# 이모지


@pytest.mark.parametrize(
    "text, expected",
    [
        ("👍", "👍"),
        (" 👍 ", "👍"),
        ("❤️", "❤️"),
        ("❤", "❤️"),  # 변형 선택자가 빠져도 찾고, 디스코드가 준 이름을 쓴다
        ("<:확인:777>", "확인:777"),
        ("<a:확인:777>", "확인:777"),
        ("<:옛이름:777>", "확인:777"),  # ID로 찾는다
        ("🎉", None),
        ("👍🏽", None),  # 피부색이 다르면 다른 반응이다
        ("<:확인:778>", None),
        ("확인", None),
        ("", None),
    ],
)
def test_match_emoji(text, expected):
    reactions = [{"emoji": THUMBS}, {"emoji": HEART}, {"emoji": CUSTOM}]

    assert slash.match_emoji(text, reactions) == expected


def test_match_emoji_when_name_is_missing():
    reactions = [{"emoji": {"id": "777", "name": None}}]

    assert slash.match_emoji("<:확인:777>", reactions) == "확인:777"


# 처리 흐름


def discord(path, params):
    """1~5번 멤버와 봇 9번. 1, 2번은 역할 10. 3번은 채널을 볼 수 없다.

    👍는 2번(일반)과 4번(슈퍼), 커스텀 이모지는 1, 2번이 눌렀다.
    """
    path = unquote(path)
    reactions = "/channels/500/messages/600/reactions/"
    if path == "/channels/500/messages/600":
        return FakeResponse(200, {"id": "600", "reactions": [{"emoji": THUMBS}, {"emoji": CUSTOM}]})
    if path == reactions + "👍":
        return FakeResponse(200, [{"id": "2"}] if params["type"] == 0 else [{"id": "4"}])
    if path == reactions + "확인:777":
        return FakeResponse(200, [{"id": "1"}, {"id": "2"}] if params["type"] == 0 else [])
    if path == "/channels/500":
        return FakeResponse(200, make_channel([overwrite(3, deny=VIEW, kind=1)]))
    if path == f"/guilds/{GUILD_ID}":
        return FakeResponse(200, make_guild())
    if path == f"/guilds/{GUILD_ID}/members":
        return FakeResponse(
            200,
            [
                member(1, [10]),
                member(2, [10]),
                member(3),
                member(4),
                member(5),
                member(9, bot=True),
            ],
        )
    return FakeResponse(404, {"code": 10008})


def run(clock, link=LINK, emoji="👍", who="@everyone", handler=discord):
    """명령을 실행해 (응답 data, 가짜 session)을 돌려준다."""
    session = FakeSession(handler)
    api = DiscordAPI("test-token", GUILD_ID, session, deadline=RESPONSE_BUDGET, clock=clock)
    interaction = {
        "type": 2,
        "guild_id": GUILD_ID,
        "data": {
            "type": 1,
            "name": "미반응",
            "options": [
                {"name": "메시지", "type": 3, "value": link},
                {"name": "이모지", "type": 3, "value": emoji},
                {"name": "대상", "type": 3, "value": who},
            ],
        },
    }
    response = dispatch(interaction, api)
    assert response["type"] == 4
    assert response["data"]["flags"] == 64
    assert response["data"]["allowed_mentions"] == {"parse": []}
    return response["data"], session


def test_everyone(clock):
    data, session = run(clock)

    assert data["content"] == "대상 4명 중 반응 2명, 미반응 2명 (채널을 볼 수 없는 1명 제외)"
    assert data["embeds"] == [{"description": "<@1> <@5>"}]
    # 메시지, 일반 반응, 슈퍼 반응, 채널, 서버, 멤버
    assert len(session.calls) == 6


def test_role_and_user_mentions(clock):
    data, _ = run(clock, who="<@&10> <@5>")

    assert data["content"] == "대상 3명 중 반응 1명, 미반응 2명"
    assert data["embeds"] == [{"description": "<@1> <@5>"}]


def test_custom_emoji(clock):
    data, _ = run(clock, emoji="<:확인:777>", who="<@&10>")

    assert data["content"] == logic.ALL_REACTED
    assert "embeds" not in data


def test_empty_target(clock):
    data, _ = run(clock, who="<@&99>")

    assert data["content"] == logic.EMPTY_TARGET


def test_emoji_not_on_message_skips_reactor_lookup(clock):
    data, session = run(clock, emoji="🎉")

    assert data["content"] == logic.NO_REACTIONS
    assert len(session.calls) == 1


def test_message_without_reactions(clock):
    """반응이 하나도 없는 메시지에는 reactions 항목이 없다."""
    data, session = run(clock, handler=lambda path, params: FakeResponse(200, {"id": "600"}))

    assert data["content"] == logic.NO_REACTIONS
    assert len(session.calls) == 1


@pytest.mark.parametrize(
    "inputs, text",
    [
        ({"link": "안녕"}, slash.BAD_LINK),
        ({"link": "https://discord.com/channels/999/500/600"}, slash.BAD_LINK),
        ({"who": "@운영진"}, slash.NO_MENTION),
    ],
)
def test_bad_input_does_not_call_discord(clock, inputs, text):
    data, session = run(clock, **inputs)

    assert data["content"] == text
    assert session.calls == []


@pytest.mark.parametrize(
    "status, error",
    [(404, NotFound), (403, Forbidden), (429, RateLimited), (500, Unavailable)],
)
def test_discord_errors_reach_app(clock, status, error):
    """디스코드 오류는 app.py가 안내로 바꾸도록 그대로 올린다."""
    with pytest.raises(error):
        run(clock, handler=lambda path, params: FakeResponse(status, {}))
