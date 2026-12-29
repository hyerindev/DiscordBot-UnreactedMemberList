"""명령어를 디스코드에 등록한다. 명령어 정의가 바뀔 때만 한 번 실행한다.

    python register_commands.py

서버 하나에만 등록하는 길드 명령어라서 바로 반영된다. 일괄 덮어쓰기는 기존
명령어를 모두 바꾸므로 항상 두 명령어를 함께 보낸다.
"""

import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

from discord_api import API_BASE, USER_AGENT
from handlers import modal, slash

COMMANDS = [slash.COMMAND, modal.COMMAND]


def register(session, app_id, guild_id, token):
    """두 명령어를 등록하고 디스코드의 응답을 돌려준다."""
    return session.put(
        f"{API_BASE}/applications/{app_id}/guilds/{guild_id}/commands",
        json=COMMANDS,
        headers={"Authorization": f"Bot {token}", "User-Agent": USER_AGENT},
        timeout=10,
    )


def main() -> int:
    load_dotenv(Path(__file__).with_name(".env"))
    names = ("DISCORD_APP_ID", "DISCORD_GUILD_ID", "DISCORD_BOT_TOKEN")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        print(f".env에 값이 없습니다: {', '.join(missing)}")
        return 1

    app_id, guild_id, token = (os.environ[name] for name in names)
    response = register(requests.Session(), app_id, guild_id, token)
    if response.status_code != 200:
        print(f"등록 실패 ({response.status_code}): {response.text}")
        return 1
    for command in response.json():
        print(f"등록됨: {command['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
