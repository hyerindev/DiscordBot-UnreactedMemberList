"""미반응자 계산과 응답 메시지 만들기.

/미반응과 우클릭 팝업이 함께 쓴다. 두 핸들러는 find_unreacted, build_result,
build_notice만 부른다. ID는 모두 문자열로 다룬다.
"""

from __future__ import annotations

from dataclasses import dataclass

ADMINISTRATOR = 1 << 3
VIEW_CHANNEL = 1 << 10
THREAD_TYPES = {10, 11, 12}  # 공지 스레드, 공개 스레드, 비공개 스레드

EPHEMERAL = 64  # 나만 보기
EMBED_DESCRIPTION_LIMIT = 4096
EMBED_TOTAL_LIMIT = 6000

NO_REACTIONS = "아무도 이 이모지로 반응하지 않았습니다."
EMPTY_TARGET = "확인할 대상이 없습니다."
ALL_REACTED = "대상 전원이 반응했습니다."
TRY_LATER = "잠시 후 다시 시도해 주세요."
NOT_FOUND = "메시지를 찾을 수 없습니다. 링크를 확인해 주세요."
BOT_FORBIDDEN = (
    "봇이 이 채널의 메시지를 볼 수 없습니다. "
    "봇에게 '채널 보기'와 '메시지 기록 보기' 권한을 주세요."
)
BOT_CONFIG = (
    "봇 설정에 문제가 있습니다. "
    "봇 토큰, 서버 ID, Server Members Intent를 확인해 주세요."
)
WRONG_GUILD = "이 서버에서는 사용할 수 없습니다."
UNSUPPORTED = "지원하지 않는 요청입니다."
UNEXPECTED = "오류가 발생했습니다."
NOT_READY = "준비 중입니다."


@dataclass(frozen=True)
class Target:
    """확인할 대상. everyone이면 서버 전체, 아니면 역할과 유저의 합집합."""

    everyone: bool = False
    role_ids: frozenset[str] = frozenset()
    user_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Result:
    status: str  # "ok" | "no_reactions" | "empty_target" | "all_reacted"
    total: int = 0  # 채널을 볼 수 없는 멤버를 제외한 뒤의 대상 인원
    reacted: int = 0
    missing: tuple[str, ...] = ()  # 미반응자 유저 ID
    hidden: int = 0  # 채널을 볼 수 없어 제외한 인원


def find_unreacted(api, channel_id, message_id, emoji, target: Target) -> Result:
    """메시지에 emoji로 반응하지 않은 대상 멤버를 찾는다.

    api: DiscordAPI. emoji: 유니코드 이모지 그대로이거나 "이름:ID".
    디스코드 호출 실패는 discord_api의 예외로 그대로 올라간다.
    """
    reactors = api.list_reactors(channel_id, message_id, emoji)
    if not reactors:
        return Result(status="no_reactions")

    channel = api.get_channel(channel_id)
    if channel.get("type") in THREAD_TYPES and channel.get("parent_id"):
        # 스레드는 권한 덮어쓰기가 없고 부모 채널의 권한을 따른다.
        channel = api.get_channel(channel["parent_id"])
    guild = api.get_guild()
    members = api.list_members()
    return compute_result(members, guild, channel, reactors, target)


def compute_result(members, guild, channel, reactors, target: Target) -> Result:
    """조회한 데이터로 결과를 계산한다. 디스코드를 호출하지 않는다."""
    if not reactors:
        return Result(status="no_reactions")

    can_view = view_checker(guild, channel)
    visible: list[str] = []
    hidden = 0
    for member in select_targets(members, target, guild["id"]):
        if can_view(member):
            visible.append(member["user"]["id"])
        else:
            hidden += 1

    if not visible:
        return Result(status="empty_target", hidden=hidden)

    missing = tuple(user_id for user_id in visible if user_id not in reactors)
    counts = dict(total=len(visible), reacted=len(visible) - len(missing), hidden=hidden)
    if not missing:
        return Result(status="all_reacted", **counts)
    return Result(status="ok", missing=missing, **counts)


def select_targets(members, target: Target, guild_id) -> list[dict]:
    """대상 멤버를 고른다. 봇 계정은 항상 뺀다."""
    # @everyone 역할의 ID는 서버 ID와 같다.
    everyone = target.everyone or guild_id in target.role_ids
    selected = []
    for member in members:
        user = member["user"]
        if user.get("bot"):
            continue
        if (
            everyone
            or user["id"] in target.user_ids
            or not target.role_ids.isdisjoint(member.get("roles", ()))
        ):
            selected.append(member)
    return selected


def view_checker(guild, channel):
    """멤버가 채널을 볼 수 있는지 판정하는 함수를 만든다.

    디스코드 문서의 계산 순서를 따른다: 소유자 → @everyone과 보유 역할의 권한
    → 관리자 → 채널 덮어쓰기(@everyone, 역할 거부/허용, 멤버).
    """
    guild_id = guild["id"]
    owner_id = guild.get("owner_id")
    role_permissions = {role["id"]: int(role["permissions"]) for role in guild["roles"]}
    everyone_permissions = role_permissions.get(guild_id, 0)
    overwrites = {
        overwrite["id"]: (int(overwrite["allow"]), int(overwrite["deny"]))
        for overwrite in channel.get("permission_overwrites") or ()
    }

    def can_view(member) -> bool:
        user_id = member["user"]["id"]
        if user_id == owner_id:
            return True

        roles = member.get("roles", ())
        permissions = everyone_permissions
        for role_id in roles:
            permissions |= role_permissions.get(role_id, 0)
        if permissions & ADMINISTRATOR:
            return True

        if guild_id in overwrites:
            allow, deny = overwrites[guild_id]
            permissions = (permissions & ~deny) | allow

        role_allow = role_deny = 0
        for role_id in roles:
            if role_id in overwrites:
                allow, deny = overwrites[role_id]
                role_allow |= allow
                role_deny |= deny
        permissions = (permissions & ~role_deny) | role_allow

        if user_id in overwrites:
            allow, deny = overwrites[user_id]
            permissions = (permissions & ~deny) | allow

        return bool(permissions & VIEW_CHANNEL)

    return can_view


def build_result(result: Result) -> dict:
    """결과를 디스코드 응답으로 만든다. 항상 나만 보기."""
    if result.status == "no_reactions":
        return build_notice(NO_REACTIONS)
    if result.status == "empty_target":
        return build_notice(EMPTY_TARGET + _hidden_note(result.hidden))
    if result.status == "all_reacted":
        return build_notice(ALL_REACTED + _hidden_note(result.hidden))

    summary = (
        f"대상 {result.total}명 중 반응 {result.reacted}명, "
        f"미반응 {len(result.missing)}명" + _hidden_note(result.hidden)
    )
    embeds = [{"description": text} for text in _pack_mentions(result.missing)]
    return _message(summary, embeds)


def build_notice(text: str) -> dict:
    """안내 한 줄을 디스코드 응답으로 만든다. 항상 나만 보기."""
    return _message(text)


def _message(content: str, embeds=None) -> dict:
    data = {
        "content": content,
        "flags": EPHEMERAL,
        "allowed_mentions": {"parse": []},
    }
    if embeds:
        data["embeds"] = embeds
    return {"type": 4, "data": data}


def _hidden_note(hidden: int) -> str:
    return f" (채널을 볼 수 없는 {hidden}명 제외)" if hidden else ""


def _pack_mentions(user_ids) -> list[str]:
    """멘션을 임베드 설명 여러 개에 나눠 담는다.

    임베드 하나에 4096자, 모두 합쳐 6000자까지. 다 담지 못하면 "외 N명"을 붙인다.
    """
    mentions = [f"<@{user_id}>" for user_id in user_ids]
    chunks, shown = _fill(mentions, EMBED_TOTAL_LIMIT)
    if shown == len(mentions):
        return chunks

    # "외 N명"이 들어갈 자리를 남기고 다시 담는다.
    reserve = len(f"외 {len(mentions)}명") + 1
    chunks, shown = _fill(mentions, EMBED_TOTAL_LIMIT - reserve)
    tail = f"외 {len(mentions) - shown}명"
    if chunks and len(chunks[-1]) + 1 + len(tail) <= EMBED_DESCRIPTION_LIMIT:
        chunks[-1] += " " + tail
    else:
        chunks.append(tail)
    return chunks


def _fill(mentions, total_limit) -> tuple[list[str], int]:
    """멘션을 순서대로 담고 (설명 목록, 담은 수)를 돌려준다. 멘션은 자르지 않는다."""
    chunks: list[str] = []
    current = ""
    used = 0  # 이미 닫은 설명들의 글자 수
    shown = 0
    for mention in mentions:
        candidate = f"{current} {mention}" if current else mention
        if len(candidate) > EMBED_DESCRIPTION_LIMIT:
            used += len(current)
            chunks.append(current)
            current, candidate = "", mention
        if used + len(candidate) > total_limit:
            break
        current = candidate
        shown += 1
    if current:
        chunks.append(current)
    return chunks, shown
