"""우클릭 메뉴 "미반응자 확인"과 팝업 제출."""

from logic import NOT_READY, build_notice

COMMAND = {
    "name": "미반응자 확인",
    "type": 3,  # 메시지 우클릭 메뉴
    "default_member_permissions": "0",  # 서버 설정 → 연동에서 허용한 역할만 사용
}


def handle_command(interaction: dict, api) -> dict:
    """우클릭 메뉴 실행을 처리해 디스코드 응답을 돌려준다."""
    return build_notice(NOT_READY)


def handle_submit(interaction: dict, api) -> dict:
    """팝업 제출을 처리해 디스코드 응답을 돌려준다."""
    return build_notice(NOT_READY)
