"""우클릭 메뉴 "미반응자 확인"과 팝업 제출."""

from logic import UNSUPPORTED, Target, build_notice, build_result, find_unreacted

COMMAND = {
    "name": "미반응자 확인",
    "type": 3,  # 메시지 우클릭 메뉴
    "default_member_permissions": "0",  # 서버 설정 → 연동에서 허용한 역할만 사용
}

MODAL = 9  # 팝업 띄우기 (응답 타입)
STRING_SELECT = 3
MENTIONABLE_SELECT = 7  # 역할과 유저를 함께 고르는 메뉴
LABEL = 18
CHECKBOX = 23
SELECT_LIMIT = 25  # 선택 메뉴의 항목 수와 고를 수 있는 수의 최대

# 제출 요청에서 값을 찾는 이름
MODAL_ID = "unreacted"
EMOJI_ID = "emoji"
TARGET_ID = "target"
EVERYONE_ID = "everyone"

NO_REACTIONS_ON_MESSAGE = "이 메시지에는 반응이 없습니다."
NO_TARGET = "대상을 고르거나 '서버 전체'를 체크해 주세요."


def handle_command(interaction: dict, api) -> dict:
    """우클릭한 메시지의 반응으로 팝업을 만들어 띄운다."""
    data = interaction["data"]
    message_id = data["target_id"]
    message = data["resolved"]["messages"][message_id]
    channel_id = message["channel_id"]

    # 요청에 담긴 메시지에 반응이 빠져 있을 수 있어, 없으면 한 번 직접 조회한다.
    reactions = message.get("reactions") or api.get_message(channel_id, message_id).get(
        "reactions"
    )
    if not reactions:
        return build_notice(NO_REACTIONS_ON_MESSAGE)
    return build_modal(channel_id, message_id, reactions)


def handle_submit(interaction: dict, api) -> dict:
    """팝업에서 고른 값으로 미반응자를 찾아 결과를 돌려준다."""
    data = interaction["data"]
    source = parse_modal_id(data.get("custom_id", ""))
    if source is None:
        return build_notice(UNSUPPORTED)

    emoji, target = read_submission(data)
    if target == Target():
        return build_notice(NO_TARGET)
    return build_result(find_unreacted(api, *source, emoji, target))


def build_modal(channel_id, message_id, reactions) -> dict:
    """이모지, 대상, 서버 전체 체크박스가 있는 팝업 응답을 만든다."""
    return {
        "type": MODAL,
        "data": {
            # 제출 요청에는 원본 메시지가 담기지 않으므로 여기에 넣어 둔다.
            "custom_id": f"{MODAL_ID}:{channel_id}:{message_id}",
            "title": "미반응자 확인",
            "components": [
                _label(
                    "이모지",
                    {
                        "type": STRING_SELECT,
                        "custom_id": EMOJI_ID,
                        "placeholder": "확인할 반응을 고르세요",
                        "options": [_option(r) for r in reactions[:SELECT_LIMIT]],
                    },
                ),
                _label(
                    "대상",
                    {
                        "type": MENTIONABLE_SELECT,
                        "custom_id": TARGET_ID,
                        "placeholder": "역할이나 유저를 고르세요",
                        # '서버 전체'만 체크할 수도 있어 필수로 두지 않는다.
                        "required": False,
                        "min_values": 0,
                        "max_values": SELECT_LIMIT,
                    },
                    f"역할과 유저를 섞어 최대 {SELECT_LIMIT}개까지 고를 수 있습니다",
                ),
                _label(
                    "서버 전체",
                    {"type": CHECKBOX, "custom_id": EVERYONE_ID},
                    "체크하면 위에서 고른 대상과 관계없이 모든 멤버를 확인합니다",
                ),
            ],
        },
    }


def parse_modal_id(custom_id: str) -> tuple[str, str] | None:
    """팝업의 custom_id에서 (채널 ID, 메시지 ID)를 꺼낸다. 형식이 다르면 None."""
    prefix, *ids = custom_id.split(":")
    if prefix != MODAL_ID or len(ids) != 2 or not all(i.isdecimal() for i in ids):
        return None
    return ids[0], ids[1]


def read_submission(data: dict) -> tuple[str, Target]:
    """제출 데이터에서 고른 이모지와 대상을 읽는다."""
    fields = {
        label["component"]["custom_id"]: label["component"]
        for label in data["components"]
        if "component" in label
    }
    emoji = fields[EMOJI_ID]["values"][0]
    if fields[EVERYONE_ID].get("value"):
        return emoji, Target(everyone=True)

    # 고른 값은 ID만 오므로, 함께 오는 역할 목록으로 역할과 유저를 구분한다.
    selected = frozenset(fields[TARGET_ID].get("values") or ())
    roles = selected & (data.get("resolved") or {}).get("roles", {}).keys()
    return emoji, Target(role_ids=roles, user_ids=selected - roles)


def _label(text, component, description=None) -> dict:
    label = {"type": LABEL, "label": text, "component": component}
    if description:
        label["description"] = description
    return label


def _option(reaction) -> dict:
    """반응 하나를 선택 항목으로 만든다. 값은 find_unreacted가 받는 이모지 형식이다.

    커스텀 이모지는 이름으로만 보여 준다. 봇이 쓸 수 없는 이모지(다른 서버의
    이모지, 삭제된 이모지)를 그림으로 넣으면 팝업 전체가 거절될 수 있다.
    """
    emoji = reaction["emoji"]
    name = emoji.get("name") or "_"  # 삭제된 커스텀 이모지는 이름이 없을 수 있다
    custom = emoji.get("id")
    return {
        "label": f":{name}:" if custom else name,
        "value": f"{name}:{custom}" if custom else name,
        "description": f"반응 {reaction['count']}개",
    }
