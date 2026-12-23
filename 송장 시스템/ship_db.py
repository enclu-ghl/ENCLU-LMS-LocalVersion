"""판매처별 동 읽기와 사람이 정한 판매처 기억하기 (AX-20261029-01 2단계).

운영 DB는 송장 프로그램 전용 계정으로 판매처·동 두 열만 읽는다. 접속 정보는 이 폴더의 .env에만 둔다.
허브는 여러 프로그램이 환경변수를 같이 쓰므로 DATABASE_URL이 아닌 전용 이름을 쓴다.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_NAME = "SHIP_DATABASE_URL"
CHOICES = HERE / "ship_channels.json"          # PC마다 따로, 커밋하지 않음


class DbError(Exception):
    """화면에 그대로 보여 줄 문구. 접속 정보는 넣지 않는다."""


def database_url() -> str:
    if os.environ.get(ENV_NAME):
        return os.environ[ENV_NAME]
    from dotenv import dotenv_values
    return dotenv_values(HERE / ".env").get(ENV_NAME) or ""


def load_dongs(url: str | None = None) -> dict[str, str]:
    """{판매처: 동}. 연결 정보가 없거나 실패하면 DbError."""
    url = database_url() if url is None else url
    if not url:
        raise DbError("DB 연결 정보가 없어 동을 표시하지 않습니다.")
    import psycopg2
    try:
        conn = psycopg2.connect(url, connect_timeout=5)
        try:
            conn.set_session(readonly=True)
            with conn.cursor() as cur:
                cur.execute("SET statement_timeout = '5s'")
                cur.execute("SELECT channel_name, dong FROM sales_channel_dong_mapping")
                return {name: dong for name, dong in cur.fetchall() if name and dong}
        finally:
            conn.close()
    except psycopg2.Error as e:
        raise DbError(f"DB에 연결하지 못해 동을 표시하지 않습니다 ({type(e).__name__}).") from None


def load_choices(path: Path = CHOICES) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_choices(choices: dict[str, str], path: Path = CHOICES) -> None:
    path.write_text(json.dumps(choices, ensure_ascii=False, indent=1), encoding="utf-8")
