import pytest
import requests

from conftest import FakeResponse, FakeSession, GUILD_ID
from discord_api import (
    USER_AGENT,
    ConfigError,
    DiscordAPI,
    DiscordError,
    Forbidden,
    NotFound,
    RateLimited,
    Unavailable,
)

REACTIONS = "/channels/500/messages/600/reactions/"


def make_api(handler, clock, deadline=2.5):
    session = FakeSession(handler)
    return DiscordAPI("test-token", GUILD_ID, session, deadline, clock), session


def members_handler(total):
    """유저 ID가 1..total인 멤버를 after와 limit에 맞춰 돌려준다."""

    def handler(path, params):
        start = int(params["after"]) + 1
        stop = min(start + params["limit"], total + 1)
        return FakeResponse(200, [{"user": {"id": str(i)}} for i in range(start, stop)])

    return handler


def reactors_handler(normal, burst):
    """일반 반응자 normal명(ID 1..), 슈퍼 반응자 burst명(ID 10001..)."""

    def handler(path, params):
        first, total = (1, normal) if params["type"] == 0 else (10001, burst)
        start = int(params.get("after", first - 1)) + 1
        stop = min(start + params["limit"], first + total)
        return FakeResponse(200, [{"id": str(i)} for i in range(start, stop)])

    return handler


def test_headers_and_timeout(clock):
    api, session = make_api(lambda path, params: FakeResponse(200, {"id": GUILD_ID}), clock)
    clock.now = 1.0

    assert api.get_guild() == {"id": GUILD_ID}

    call = session.calls[0]
    assert call["path"] == f"/guilds/{GUILD_ID}"
    assert call["headers"] == {"Authorization": "Bot test-token", "User-Agent": USER_AGENT}
    assert call["timeout"] == pytest.approx(1.5)  # 마감까지 남은 시간


def test_get_message_path(clock):
    api, session = make_api(lambda path, params: FakeResponse(200, {"id": "600"}), clock)

    assert api.get_message("500", "600") == {"id": "600"}
    assert session.calls[0]["path"] == "/channels/500/messages/600"


@pytest.mark.parametrize("total, calls", [(0, 1), (999, 1), (1000, 2), (1001, 2), (2500, 3)])
def test_list_members_pages(clock, total, calls):
    api, session = make_api(members_handler(total), clock)

    members = api.list_members()

    assert [m["user"]["id"] for m in members] == [str(i) for i in range(1, total + 1)]
    assert len(session.calls) == calls
    assert session.calls[0]["params"] == {"limit": 1000, "after": "0"}


@pytest.mark.parametrize("normal, calls", [(0, 2), (99, 2), (100, 3), (101, 3)])
def test_list_reactors_pages(clock, normal, calls):
    api, session = make_api(reactors_handler(normal, 0), clock)

    reactors = api.list_reactors("500", "600", "👍")

    assert reactors == {str(i) for i in range(1, normal + 1)}
    assert len(session.calls) == calls


def test_list_reactors_merges_normal_and_burst(clock):
    api, session = make_api(reactors_handler(2, 3), clock)

    reactors = api.list_reactors("500", "600", "👍")

    assert reactors == {"1", "2", "10001", "10002", "10003"}
    assert [call["params"]["type"] for call in session.calls] == [0, 1]


@pytest.mark.parametrize(
    "emoji, encoded",
    [("👍", "%F0%9F%91%8D"), ("party:123456", "party%3A123456")],
)
def test_list_reactors_encodes_emoji(clock, emoji, encoded):
    api, session = make_api(reactors_handler(0, 0), clock)

    api.list_reactors("500", "600", emoji)

    assert session.calls[0]["path"] == REACTIONS + encoded


def test_unknown_emoji_means_no_reactors(clock):
    api, _ = make_api(
        lambda path, params: FakeResponse(400, {"code": 10014, "message": "Unknown Emoji"}),
        clock,
    )

    assert api.list_reactors("500", "600", "nope:1") == set()


@pytest.mark.parametrize(
    "status, body, error",
    [
        (404, {"code": 10008}, NotFound),
        (404, {"code": 10003}, NotFound),
        (403, {"code": 50001}, Forbidden),
        (401, {"code": 0}, ConfigError),
        (429, {"retry_after": 1.5}, RateLimited),
        (500, None, Unavailable),
        (503, None, Unavailable),
        (400, {"code": 50035}, DiscordError),
    ],
)
def test_channel_errors(clock, status, body, error):
    api, session = make_api(lambda path, params: FakeResponse(status, body), clock)

    with pytest.raises(error) as raised:
        api.get_message("500", "600")

    assert type(raised.value) is error
    assert len(session.calls) == 1  # 재시도하지 않는다


@pytest.mark.parametrize("status", [401, 403, 404])
@pytest.mark.parametrize("call", ["get_guild", "list_members"])
def test_guild_errors_are_config_errors(clock, status, call):
    api, _ = make_api(lambda path, params: FakeResponse(status, {"code": 0}), clock)

    with pytest.raises(ConfigError):
        getattr(api, call)()


@pytest.mark.parametrize("error", [requests.Timeout(), requests.ConnectionError()])
def test_network_failure_is_unavailable(clock, error):
    api, _ = make_api(lambda path, params: error, clock)

    with pytest.raises(Unavailable):
        api.get_channel("500")


def test_invalid_json_is_unavailable(clock):
    api, _ = make_api(lambda path, params: FakeResponse(200, None), clock)

    with pytest.raises(Unavailable):
        api.get_channel("500")


def test_no_call_after_deadline(clock):
    api, session = make_api(lambda path, params: FakeResponse(200, {}), clock)
    clock.now = 2.5

    with pytest.raises(Unavailable):
        api.get_channel("500")

    assert session.calls == []


def test_deadline_stops_paging(clock):
    """페이지를 읽는 도중 마감을 넘기면 다음 페이지를 부르지 않는다."""
    pages = members_handler(3000)

    def slow(path, params):
        clock.now += 1.5
        return pages(path, params)

    api, session = make_api(slow, clock)

    with pytest.raises(Unavailable):
        api.list_members()

    assert len(session.calls) == 2
