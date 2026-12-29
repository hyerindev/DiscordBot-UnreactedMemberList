"""테스트 공통 도구. 디스코드에 접속하지 않고 가짜 응답으로 검사한다."""

import os

# app 모듈은 불러올 때 환경 변수를 읽는다. 실제 값 대신 가짜 값을 넣어 둔다.
os.environ.setdefault("DISCORD_PUBLIC_KEY", "00" * 32)
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")
os.environ.setdefault("DISCORD_GUILD_ID", "100")

import pytest

GUILD_ID = "100"
OWNER_ID = "1"
VIEW = 1 << 10
ADMIN = 1 << 3


class FakeResponse:
    def __init__(self, status_code=200, body=None, headers=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = str(body)

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSession:
    """requests.Session 대역. handler(path, params)가 FakeResponse를 돌려준다."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        path = url.split("/api/v10", 1)[1]
        self.calls.append(
            {"path": path, "params": params, "headers": headers, "timeout": timeout}
        )
        result = self.handler(path, params or {})
        if isinstance(result, Exception):
            raise result
        return result

    def put(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return FakeResponse(200, json)


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def member(user_id, roles=(), bot=False):
    user = {"id": str(user_id)}
    if bot:
        user["bot"] = True
    return {"user": user, "roles": [str(role) for role in roles]}


def role(role_id, permissions=0):
    return {"id": str(role_id), "permissions": str(permissions)}


def overwrite(target_id, allow=0, deny=0, kind=0):
    return {"id": str(target_id), "type": kind, "allow": str(allow), "deny": str(deny)}


def make_guild(roles=(), everyone=VIEW):
    return {
        "id": GUILD_ID,
        "owner_id": OWNER_ID,
        "roles": [role(GUILD_ID, everyone), *roles],
    }


def make_channel(overwrites=(), channel_id="500", kind=0, parent_id=None):
    channel = {
        "id": channel_id,
        "type": kind,
        "permission_overwrites": list(overwrites),
    }
    if parent_id:
        channel["parent_id"] = parent_id
    return channel


@pytest.fixture
def clock():
    return FakeClock()
