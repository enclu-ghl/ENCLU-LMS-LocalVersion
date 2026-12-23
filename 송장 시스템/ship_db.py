"""판매처별 동·피킹존 위치 읽기와 사람이 정한 판매처 기억하기 (AX-20261029-01 2단계).

웹앱과 같은 DB 연결을 쓴다(사용자 결정, 2026-12-23). 접속 정보를 복사해 두지 않고 웹앱의 .env를 그대로 읽는다.
웹 계정은 쓰기도 되므로 여기서는 항상 읽기 전용으로 연결한다.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_NAME = "DATABASE_URL"
ENV_FILES = (HERE / ".env", HERE.parent / "웹으로 진행 중인 건" / ".env")      # 앞의 것이 우선
CHOICES = HERE / "ship_channels.json"          # PC마다 따로, 커밋하지 않음


class DbError(Exception):
    """화면에 그대로 보여 줄 문구. 접속 정보는 넣지 않는다."""


def database_url() -> str:
    if os.environ.get(ENV_NAME):
        return os.environ[ENV_NAME]
    from dotenv import dotenv_values
    return next((v for f in ENV_FILES if (v := dotenv_values(f).get(ENV_NAME))), "")


def connect():
    """출력 기록용 연결(읽기·쓰기). 연결하지 못하면 DbError."""
    url = database_url()
    if not url:
        raise DbError("DB 연결 정보가 없습니다.")
    import psycopg2
    try:
        return psycopg2.connect(url, connect_timeout=5, application_name="enclu-ship",
                                options="-c statement_timeout=60000", keepalives_idle=30)
    except psycopg2.Error as e:
        raise DbError(f"DB에 연결하지 못했습니다 ({type(e).__name__}).") from None


@dataclass(frozen=True)
class Maps:
    dongs: dict[str, str]            # 판매처 → 동
    zones: dict[str, str]            # 옵션코드 → 피킹 위치 (위치가 둘 이상인 코드는 뺀다)
    zones_at: date | None            # 피킹존 자료를 마지막으로 올린 날


def load_maps(url: str | None = None) -> Maps:
    """판매처별 동과 웹앱 재고 할당의 피킹존 자료. 연결 정보가 없거나 실패하면 DbError."""
    url = database_url() if url is None else url
    if not url:
        raise DbError("DB 연결 정보가 없어 동과 빈 위치를 표시하지 않습니다.")
    import psycopg2
    try:
        conn = psycopg2.connect(url, connect_timeout=5)
        try:
            conn.set_session(readonly=True)
            with conn.cursor() as cur:
                cur.execute("SET statement_timeout = '5s'")
                cur.execute("SELECT channel_name, dong FROM sales_channel_dong_mapping")
                dongs = {name: dong for name, dong in cur.fetchall() if name and dong}
                cur.execute("SELECT trim(option_code), location, updated_at::date FROM alloc_picking_zone")
                rows = cur.fetchall()
        finally:
            conn.close()
    except psycopg2.Error as e:
        raise DbError(f"DB에서 읽지 못해 동과 빈 위치를 표시하지 않습니다 ({type(e).__name__}).") from None
    found: dict[str, set[str]] = {}
    for code, loc, _ in rows:
        if code and (loc or "").strip():
            found.setdefault(code, set()).add(loc.strip())
    return Maps(dongs, {code: min(locs) for code, locs in found.items() if len(locs) == 1},
                max((at for *_, at in rows if at), default=None))


def load_choices(path: Path = CHOICES) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_choices(choices: dict[str, str], path: Path = CHOICES) -> None:
    path.write_text(json.dumps(choices, ensure_ascii=False, indent=1), encoding="utf-8")
