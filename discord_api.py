"""디스코드 REST API 호출.

웹앱은 3초 안에 응답해야 하므로 모든 호출은 마감 시각(deadline)을 넘기지 않는다.
429는 기다렸다 재시도하지 않고 바로 예외로 알린다.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import quote

import requests

API_BASE = "https://discord.com/api/v10"
USER_AGENT = (
    "DiscordBot (https://github.com/hyerindev/DiscordBot-UnreactedMemberList, 1.0)"
)

MEMBER_PAGE_SIZE = 1000
REACTION_PAGE_SIZE = 100
REACTION_TYPES = (0, 1)  # 0 일반, 1 슈퍼
UNKNOWN_EMOJI = 10014

log = logging.getLogger(__name__)


class DiscordError(Exception):
    """디스코드 호출 실패. 아래 예외들의 부모."""


class NotFound(DiscordError):
    """채널이나 메시지가 없다 (404)."""


class Forbidden(DiscordError):
    """봇이 채널이나 메시지를 볼 권한이 없다 (403)."""


class ConfigError(DiscordError):
    """봇 설정 문제. 토큰 오류, 서버 ID 오류, Server Members Intent 꺼짐."""


class RateLimited(DiscordError):
    """디스코드가 요청을 일시적으로 막았다 (429)."""


class Unavailable(DiscordError):
    """시간 초과, 연결 실패, 디스코드 서버 오류 (5xx)."""


class _UnknownEmoji(DiscordError):
    """반응 조회에서 이모지를 찾지 못했다 (10014). 반응자 0명으로 다룬다."""


class DiscordAPI:
    """봇 토큰으로 서버 하나를 조회한다. 요청 하나마다 새로 만든다.

    session: requests.Session. 연결을 재사용하도록 앱이 하나를 계속 넘긴다.
    deadline: clock() 기준 마감 시각. 지나면 호출하지 않고 Unavailable을 던진다.
    """

    def __init__(self, token, guild_id, session, deadline, clock=time.monotonic):
        self.guild_id = str(guild_id)
        self._session = session
        self._deadline = deadline
        self._clock = clock
        self._headers = {
            "Authorization": f"Bot {token}",
            "User-Agent": USER_AGENT,
        }

    def get_guild(self) -> dict:
        """서버 정보. 소유자 ID(owner_id)와 역할 목록(roles)이 함께 온다."""
        return self._get(f"/guilds/{self.guild_id}", guild_scope=True)

    def get_channel(self, channel_id) -> dict:
        return self._get(f"/channels/{channel_id}")

    def get_message(self, channel_id, message_id) -> dict:
        return self._get(f"/channels/{channel_id}/messages/{message_id}")

    def list_members(self) -> list[dict]:
        """서버 멤버 전체. 1000명씩 끝까지 읽는다."""
        members: list[dict] = []
        after = "0"
        while True:
            page = self._get(
                f"/guilds/{self.guild_id}/members",
                {"limit": MEMBER_PAGE_SIZE, "after": after},
                guild_scope=True,
            )
            members.extend(page)
            if len(page) < MEMBER_PAGE_SIZE:
                return members
            after = page[-1]["user"]["id"]

    def list_reactors(self, channel_id, message_id, emoji) -> set[str]:
        """이 이모지로 반응한 유저 ID 전체. 일반 반응과 슈퍼 반응을 합친다.

        emoji: 유니코드 이모지 그대로이거나 커스텀 이모지의 "이름:ID".
        """
        path = (
            f"/channels/{channel_id}/messages/{message_id}"
            f"/reactions/{quote(emoji, safe='')}"
        )
        users: set[str] = set()
        for reaction_type in REACTION_TYPES:
            after = None
            while True:
                params = {"limit": REACTION_PAGE_SIZE, "type": reaction_type}
                if after:
                    params["after"] = after
                try:
                    page = self._get(path, params)
                except _UnknownEmoji:
                    return set()
                users.update(user["id"] for user in page)
                if len(page) < REACTION_PAGE_SIZE:
                    break
                after = page[-1]["id"]
        return users

    def _get(self, path, params=None, *, guild_scope=False):
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            raise Unavailable("마감 시각을 넘겨 호출하지 않음")

        started = self._clock()
        try:
            response = self._session.get(
                API_BASE + path,
                params=params,
                headers=self._headers,
                timeout=remaining,
            )
        except requests.RequestException as error:
            raise Unavailable(f"연결 실패 또는 시간 초과: {type(error).__name__}") from error
        elapsed_ms = (self._clock() - started) * 1000
        status = response.status_code
        log.info("GET %s -> %s (%.0f ms)", path, status, elapsed_ms)

        if status == 200:
            try:
                return response.json()
            except ValueError as error:
                raise Unavailable("응답을 읽을 수 없음") from error
        if status == 429:
            raise RateLimited(f"429 (Retry-After: {response.headers.get('Retry-After')})")
        if status >= 500:
            raise Unavailable(f"디스코드 서버 오류 {status}")

        if _error_code(response) == UNKNOWN_EMOJI:
            raise _UnknownEmoji()
        if status == 401 or (guild_scope and status in (403, 404)):
            raise ConfigError(f"{status} {path}")
        if status == 403:
            raise Forbidden(path)
        if status == 404:
            raise NotFound(path)
        raise DiscordError(f"{status} {path}")


def _error_code(response):
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None
