"""디스코드 Interactions Endpoint.

디스코드가 명령어와 팝업 제출을 POST /interactions로 보낸다. 서명을 검증하고,
요청 종류별로 핸들러에 넘기고, 3초 안에 결과를 응답한다.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

import logic
from discord_api import (
    ConfigError,
    DiscordAPI,
    Forbidden,
    NotFound,
    RateLimited,
    Unavailable,
)
from handlers import modal, slash

PING = 1
APPLICATION_COMMAND = 2
MODAL_SUBMIT = 5
SLASH_COMMAND = 1
MESSAGE_COMMAND = 3

# 디스코드는 3초 안에 응답을 요구한다. 여유를 두고 2.5초에서 조회를 멈춘다.
RESPONSE_BUDGET = 2.5

NOTICES = {
    NotFound: logic.NOT_FOUND,
    Forbidden: logic.BOT_FORBIDDEN,
    ConfigError: logic.BOT_CONFIG,
    RateLimited: logic.TRY_LATER,
    Unavailable: logic.TRY_LATER,
}

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Config:
    public_key: str
    bot_token: str
    guild_id: str


def load_config() -> Config:
    """환경 변수에서 설정을 읽는다. app.py 옆의 .env가 있으면 먼저 로드한다."""
    load_dotenv(Path(__file__).with_name(".env"))
    names = ("DISCORD_PUBLIC_KEY", "DISCORD_BOT_TOKEN", "DISCORD_GUILD_ID")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"환경 변수가 없습니다: {', '.join(missing)}")
    return Config(*(os.environ[name] for name in names))


def verify_signature(public_key: str, signature, timestamp, body: bytes) -> bool:
    """디스코드 서명(Ed25519)을 검증한다. 대상은 타임스탬프 + 요청 본문 원문."""
    if not signature or not timestamp:
        return False
    try:
        VerifyKey(bytes.fromhex(public_key)).verify(
            timestamp.encode() + body, bytes.fromhex(signature)
        )
    except (BadSignatureError, ValueError, TypeError):
        return False
    return True


def dispatch(interaction: dict, api) -> dict:
    """요청 종류에 맞는 핸들러를 부른다."""
    kind = interaction.get("type")
    if kind == APPLICATION_COMMAND:
        command_type = interaction.get("data", {}).get("type")
        if command_type == SLASH_COMMAND:
            return slash.handle(interaction, api)
        if command_type == MESSAGE_COMMAND:
            return modal.handle_command(interaction, api)
    elif kind == MODAL_SUBMIT:
        return modal.handle_submit(interaction, api)
    return logic.build_notice(logic.UNSUPPORTED)


def create_app(config: Config | None = None, session=None, clock=time.monotonic) -> Flask:
    config = config or load_config()
    try:
        VerifyKey(bytes.fromhex(config.public_key))
    except Exception as error:
        raise RuntimeError("DISCORD_PUBLIC_KEY가 올바르지 않습니다") from error
    session = session or requests.Session()  # 연결 재사용
    app = Flask(__name__)

    @app.post("/interactions")
    def interactions():
        started = clock()
        body = request.get_data()
        if not verify_signature(
            config.public_key,
            request.headers.get("X-Signature-Ed25519"),
            request.headers.get("X-Signature-Timestamp"),
            body,
        ):
            return "invalid request signature", 401

        try:
            interaction = json.loads(body)
        except ValueError:
            return "invalid json", 400
        if not isinstance(interaction, dict):
            return "invalid json", 400

        if interaction.get("type") == PING:
            return jsonify({"type": 1})
        if interaction.get("guild_id") != config.guild_id:
            return jsonify(logic.build_notice(logic.WRONG_GUILD))

        api = DiscordAPI(
            config.bot_token,
            config.guild_id,
            session,
            deadline=started + RESPONSE_BUDGET,
            clock=clock,
        )
        try:
            response = dispatch(interaction, api)
        except tuple(NOTICES) as error:
            log.warning("디스코드 호출 실패: %s: %s", type(error).__name__, error)
            text = next(t for cls, t in NOTICES.items() if isinstance(error, cls))
            response = logic.build_notice(text)
        except Exception:
            log.exception("예상하지 못한 오류")
            response = logic.build_notice(logic.UNEXPECTED)
        log.info("응답까지 %.0f ms", (clock() - started) * 1000)
        return jsonify(response)

    return app


logging.basicConfig(level=logging.INFO)
app = create_app()
