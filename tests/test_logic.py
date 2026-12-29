import pytest

from conftest import (
    ADMIN,
    GUILD_ID,
    OWNER_ID,
    VIEW,
    make_channel,
    make_guild,
    member,
    overwrite,
    role,
)
from logic import (
    ALL_REACTED,
    EMPTY_TARGET,
    NO_REACTIONS,
    Result,
    Target,
    build_notice,
    build_result,
    compute_result,
    find_unreacted,
    select_targets,
    view_checker,
)

EVERYONE = Target(everyone=True)


# 채널 보기 권한


def can_view(who, guild, channel):
    return view_checker(guild, channel)(who)


def test_everyone_can_view_public_channel():
    assert can_view(member(2), make_guild(), make_channel())


def test_everyone_denied_hides_channel():
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW)])

    assert not can_view(member(2), make_guild(), channel)


def test_owner_always_views():
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW)])

    assert can_view(member(OWNER_ID), make_guild(), channel)


def test_administrator_bypasses_overwrites():
    guild = make_guild([role(10, ADMIN)])
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW), overwrite(2, deny=VIEW, kind=1)])

    assert can_view(member(2, [10]), guild, channel)


def test_role_allow_beats_everyone_deny():
    guild = make_guild([role(10)])
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW), overwrite(10, allow=VIEW)])

    assert can_view(member(2, [10]), guild, channel)
    assert not can_view(member(3), guild, channel)


def test_role_allow_beats_other_role_deny():
    """역할 덮어쓰기는 거부를 모두 뺀 다음 허용을 모두 더한다. 역할 순서와 무관하다."""
    guild = make_guild([role(10), role(11)])
    channel = make_channel([overwrite(10, deny=VIEW), overwrite(11, allow=VIEW)])

    assert can_view(member(2, [10, 11]), guild, channel)
    assert can_view(member(2, [11, 10]), guild, channel)
    assert not can_view(member(3, [10]), guild, channel)


def test_member_deny_beats_role_allow():
    guild = make_guild([role(10)])
    channel = make_channel([overwrite(10, allow=VIEW), overwrite(2, deny=VIEW, kind=1)])

    assert not can_view(member(2, [10]), guild, channel)


def test_member_allow_beats_role_deny():
    guild = make_guild([role(10)])
    channel = make_channel([overwrite(10, deny=VIEW), overwrite(2, allow=VIEW, kind=1)])

    assert can_view(member(2, [10]), guild, channel)


def test_base_permission_missing_without_overwrites():
    """@everyone 역할에 채널 보기가 없으면 역할로 받아야 한다."""
    guild = make_guild([role(10, VIEW)], everyone=0)

    assert can_view(member(2, [10]), guild, make_channel())
    assert not can_view(member(3), guild, make_channel())


def test_channel_without_overwrites_field():
    assert can_view(member(2), make_guild(), {"id": "500", "type": 0})


# 대상 집합


def ids(members):
    return [m["user"]["id"] for m in members]


MEMBERS = [member(1), member(2, [10]), member(3, [11]), member(4, [10, 11]), member(9, [10], bot=True)]


def test_targets_everyone_excludes_bots():
    assert ids(select_targets(MEMBERS, EVERYONE, GUILD_ID)) == ["1", "2", "3", "4"]


def test_targets_by_role():
    target = Target(role_ids=frozenset({"10"}))

    assert ids(select_targets(MEMBERS, target, GUILD_ID)) == ["2", "4"]


def test_targets_role_and_user_overlap_counts_once():
    target = Target(role_ids=frozenset({"10"}), user_ids=frozenset({"2", "3"}))

    assert ids(select_targets(MEMBERS, target, GUILD_ID)) == ["2", "3", "4"]


def test_targets_ignore_users_who_left():
    target = Target(user_ids=frozenset({"3", "777"}))

    assert ids(select_targets(MEMBERS, target, GUILD_ID)) == ["3"]


def test_targets_everyone_role_id_means_everyone():
    target = Target(role_ids=frozenset({GUILD_ID}))

    assert ids(select_targets(MEMBERS, target, GUILD_ID)) == ["1", "2", "3", "4"]


def test_targets_bot_mentioned_directly_is_excluded():
    target = Target(user_ids=frozenset({"9"}))

    assert select_targets(MEMBERS, target, GUILD_ID) == []


# 차집합


def compute(reactors, target=EVERYONE, channel=None, members=MEMBERS):
    return compute_result(members, make_guild(), channel or make_channel(), set(reactors), target)


def test_some_missing():
    assert compute({"2", "4"}) == Result(
        status="ok", total=4, reacted=2, missing=("1", "3"), hidden=0
    )


def test_all_reacted():
    assert compute({"1", "2", "3", "4"}) == Result(status="all_reacted", total=4, reacted=4)


def test_no_reactions():
    assert compute(set()) == Result(status="no_reactions")


def test_empty_target():
    result = compute({"1"}, Target(role_ids=frozenset({"999"})))

    assert result == Result(status="empty_target")


def test_reactions_from_non_targets_are_ignored():
    result = compute({"1", "3", "9", "777"}, Target(role_ids=frozenset({"10"})))

    assert result == Result(status="ok", total=2, reacted=0, missing=("2", "4"))


def test_hidden_members_are_excluded_and_counted():
    """채널을 볼 수 없는 멤버는 대상에서 빼고 수만 센다. 반응 + 미반응 = 대상."""
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW), overwrite(10, allow=VIEW)])

    result = compute({"2"}, channel=channel)

    # 3번은 채널을 볼 수 없다. 1번은 서버 소유자라서 볼 수 있다.
    assert result == Result(status="ok", total=3, reacted=1, missing=("1", "4"), hidden=1)
    assert result.reacted + len(result.missing) == result.total


def test_everyone_hidden_is_empty_target():
    channel = make_channel([overwrite(GUILD_ID, deny=VIEW)])
    members = [member(2), member(3)]

    result = compute({"2"}, channel=channel, members=members)

    assert result == Result(status="empty_target", hidden=2)


# find_unreacted


class FakeAPI:
    guild_id = GUILD_ID

    def __init__(self, reactors, channels, members=MEMBERS):
        self.reactors = set(reactors)
        self.channels = {c["id"]: c for c in channels}
        self.members = members
        self.calls = []

    def list_reactors(self, channel_id, message_id, emoji):
        self.calls.append(("list_reactors", channel_id, message_id, emoji))
        return self.reactors

    def get_channel(self, channel_id):
        self.calls.append(("get_channel", channel_id))
        return self.channels[channel_id]

    def get_guild(self):
        self.calls.append(("get_guild",))
        return make_guild()

    def list_members(self):
        self.calls.append(("list_members",))
        return self.members


def test_find_unreacted():
    api = FakeAPI({"2", "4"}, [make_channel()])

    result = find_unreacted(api, "500", "600", "👍", EVERYONE)

    assert result == Result(status="ok", total=4, reacted=2, missing=("1", "3"))
    assert api.calls[0] == ("list_reactors", "500", "600", "👍")


def test_find_unreacted_stops_early_without_reactions():
    api = FakeAPI(set(), [make_channel()])

    assert find_unreacted(api, "500", "600", "👍", EVERYONE) == Result(status="no_reactions")
    assert [call[0] for call in api.calls] == ["list_reactors"]


@pytest.mark.parametrize("thread_type", [10, 11, 12])
def test_thread_uses_parent_channel_permissions(thread_type):
    parent = make_channel([overwrite(GUILD_ID, deny=VIEW), overwrite(10, allow=VIEW)])
    thread = make_channel(channel_id="501", kind=thread_type, parent_id="500")
    api = FakeAPI({"2"}, [parent, thread])

    result = find_unreacted(api, "501", "600", "👍", EVERYONE)

    assert ("get_channel", "500") in api.calls
    assert result.hidden == 1
    assert result.total == 3


# 결과 메시지


def data(response):
    assert response["type"] == 4
    assert response["data"]["flags"] == 64  # 나만 보기
    assert response["data"]["allowed_mentions"] == {"parse": []}
    return response["data"]


def embed_lengths(response):
    return [len(embed["description"]) for embed in data(response).get("embeds", [])]


def snowflakes(count):
    return tuple(str(10**18 + i) for i in range(count))


def ok_result(count, hidden=0):
    return Result(status="ok", total=count + 5, reacted=5, missing=snowflakes(count), hidden=hidden)


def test_notice():
    body = data(build_notice("안내"))

    assert body["content"] == "안내"
    assert "embeds" not in body


def test_result_with_one_missing():
    body = data(build_result(Result(status="ok", total=42, reacted=41, missing=("7",))))

    assert body["content"] == "대상 42명 중 반응 41명, 미반응 1명"
    assert body["embeds"] == [{"description": "<@7>"}]


def test_result_shows_hidden_count():
    body = data(build_result(ok_result(1, hidden=3)))

    assert body["content"] == "대상 6명 중 반응 5명, 미반응 1명 (채널을 볼 수 없는 3명 제외)"


@pytest.mark.parametrize(
    "result, text",
    [
        (Result(status="no_reactions"), NO_REACTIONS),
        (Result(status="empty_target"), EMPTY_TARGET),
        (Result(status="empty_target", hidden=2), EMPTY_TARGET + " (채널을 볼 수 없는 2명 제외)"),
        (Result(status="all_reacted", total=3, reacted=3), ALL_REACTED),
    ],
)
def test_status_notices(result, text):
    body = data(build_result(result))

    assert body["content"] == text
    assert "embeds" not in body


@pytest.mark.parametrize("count", [1, 100, 177, 178, 250, 260, 261, 400, 1000])
def test_result_fits_discord_limits(count):
    response = build_result(ok_result(count))
    lengths = embed_lengths(response)
    text = " ".join(embed["description"] for embed in data(response)["embeds"])

    assert all(length <= 4096 for length in lengths)
    assert sum(lengths) <= 6000
    assert len(lengths) <= 10
    assert len(data(response)["content"]) <= 2000

    # 멘션은 중간에서 잘리지 않고, 보인 수 + "외 N명" = 전체
    words = text.split(" ")
    shown = [word for word in words if word.startswith("<@")]
    assert shown == [f"<@{user_id}>" for user_id in snowflakes(len(shown))]
    if len(shown) < count:
        assert words[-2:] == ["외", f"{count - len(shown)}명"]
    else:
        assert len(words) == count


def test_all_mentions_shown_when_they_fit():
    response = build_result(ok_result(250))

    assert "외" not in data(response)["embeds"][-1]["description"]
    assert len(embed_lengths(response)) == 2


def test_long_list_is_truncated():
    response = build_result(ok_result(400))
    last = data(response)["embeds"][-1]["description"]

    assert last.endswith("명") and " 외 " in last
