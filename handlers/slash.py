"""/미반응 슬래시 커맨드."""

from __future__ import annotations

import re

from logic import Result, Target, build_notice, build_result, find_unreacted

COMMAND = {
    "name": "미반응",
    "type": 1,  # 슬래시 커맨드
    "description": "메시지에 특정 이모지로 반응하지 않은 멤버를 확인합니다",
    "default_member_permissions": "0",  # 서버 설정 → 연동에서 허용한 역할만 사용
    "options": [
        {
            "name": "메시지",
            "description": "메시지 링크 (메시지 우클릭 → 메시지 링크 복사)",
            "type": 3,  # 문자열
            "required": True,
        },
        {
            "name": "이모지",
            "description": "확인할 반응 이모지",
            "type": 3,
            "required": True,
        },
        {
            "name": "대상",
            "description": "@everyone 또는 역할과 유저 멘션 (예: @운영진 @14기 @홍길동)",
            "type": 3,
            "required": True,
        },
    ],
}

BAD_LINK = (
    "메시지 링크를 확인해 주세요. "
    "이 서버의 메시지를 우클릭하고 '메시지 링크 복사'로 복사한 링크를 넣어 주세요."
)
NO_MENTION = (
    "대상을 멘션으로 입력해 주세요. 예: `@everyone` 또는 `@운영진 @14기 @홍길동`"
)

# 테스트 버전 앱(ptb, canary)과 예전 주소(discordapp.com)에서 복사한 링크도 받는다.
MESSAGE_LINK = re.compile(
    r"https?://(?:(?:www|ptb|canary)\.)?discord(?:app)?\.com"
    r"/channels/([0-9]+)/([0-9]+)/([0-9]+)/?"
)
CUSTOM_EMOJI = re.compile(r"<a?:(\w+):([0-9]+)>")
USER_MENTION = re.compile(r"<@!?([0-9]+)>")
ROLE_MENTION = re.compile(r"<@&([0-9]+)>")
VARIATION_SELECTOR = "\ufe0f"  # 그림 모양으로 표시하라는 문자. 기기에 따라 빠지기도 한다


def handle(interaction: dict, api) -> dict:
    """/미반응 실행을 처리해 디스코드 응답을 돌려준다."""
    options = {
        option["name"]: option["value"] for option in interaction["data"]["options"]
    }

    # 입력 형식은 디스코드를 호출하기 전에 모두 확인한다.
    link = parse_link(options["메시지"], interaction["guild_id"])
    if link is None:
        return build_notice(BAD_LINK)
    target = parse_target(options["대상"])
    if target is None:
        return build_notice(NO_MENTION)

    channel_id, message_id = link
    message = api.get_message(channel_id, message_id)
    emoji = match_emoji(options["이모지"], message.get("reactions") or ())
    if emoji is None:
        return build_result(Result(status="no_reactions"))
    return build_result(find_unreacted(api, channel_id, message_id, emoji, target))


def parse_link(text: str, guild_id: str) -> tuple[str, str] | None:
    """메시지 링크에서 (채널 ID, 메시지 ID)를 꺼낸다.

    링크 형식이 아니거나 다른 서버의 링크면 None.
    """
    match = MESSAGE_LINK.fullmatch(text.strip())
    if match is None or match[1] != guild_id:
        return None
    return match[2], match[3]


def parse_target(text: str) -> Target | None:
    """문자열에서 @everyone, 역할 멘션, 유저 멘션을 모두 찾는다. 하나도 없으면 None."""
    target = Target(
        everyone="@everyone" in text,
        role_ids=frozenset(ROLE_MENTION.findall(text)),
        user_ids=frozenset(USER_MENTION.findall(text)),
    )
    return None if target == Target() else target


def match_emoji(text: str, reactions) -> str | None:
    """입력한 이모지를 메시지의 반응 목록에서 찾는다.

    find_unreacted에 넘길 형식(유니코드 그대로 또는 "이름:ID")으로 돌려준다.
    그 이모지의 반응이 없으면 None.
    """
    text = text.strip()
    custom = CUSTOM_EMOJI.fullmatch(text)
    for reaction in reactions:
        emoji = reaction["emoji"]
        if custom:
            if emoji.get("id") == custom[2]:
                # 서버에서 삭제된 이모지는 이름이 비어 올 수 있다.
                return f"{emoji.get('name') or custom[1]}:{custom[2]}"
        elif not emoji.get("id") and _plain(emoji["name"]) == _plain(text):
            return emoji["name"]
    return None


def _plain(emoji: str) -> str:
    return emoji.replace(VARIATION_SELECTOR, "")
