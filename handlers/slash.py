"""/미반응 슬래시 커맨드."""

from logic import NOT_READY, build_notice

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


def handle(interaction: dict, api) -> dict:
    """/미반응 실행을 처리해 디스코드 응답을 돌려준다."""
    return build_notice(NOT_READY)
