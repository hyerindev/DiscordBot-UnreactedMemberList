import re

import register_commands
from conftest import FakeSession
from discord_api import USER_AGENT
from handlers import modal, slash

# 디스코드 문서의 슬래시 커맨드와 옵션 이름 규칙 (\w는 한글을 포함한다)
NAME = re.compile(r"^[-\w]{1,32}$")


def test_slash_command_definition():
    command = slash.COMMAND

    assert command["name"] == "미반응"
    assert command["type"] == 1
    assert 1 <= len(command["description"]) <= 100
    assert command["default_member_permissions"] == "0"
    assert [option["name"] for option in command["options"]] == ["메시지", "이모지", "대상"]
    for option in command["options"]:
        assert option["type"] == 3  # 문자열
        assert option["required"] is True
        assert 1 <= len(option["description"]) <= 100
        assert NAME.match(option["name"])
    assert NAME.match(command["name"])
    assert command["name"] == command["name"].lower()


def test_message_command_definition():
    command = modal.COMMAND

    assert command["name"] == "미반응자 확인"
    assert command["type"] == 3
    assert command["default_member_permissions"] == "0"
    assert not command.get("description")  # 메시지 명령어는 설명을 쓰지 않는다
    assert "options" not in command


def test_register_sends_both_commands():
    session = FakeSession(None)

    response = register_commands.register(session, "111", "222", "test-token")

    call = session.calls[0]
    assert call["url"] == "https://discord.com/api/v10/applications/111/guilds/222/commands"
    assert call["json"] == [slash.COMMAND, modal.COMMAND]
    assert call["headers"] == {"Authorization": "Bot test-token", "User-Agent": USER_AGENT}
    assert response.status_code == 200
