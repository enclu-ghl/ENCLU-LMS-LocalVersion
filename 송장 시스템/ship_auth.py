"""직원 코드 로그인 (AX-20261029-01 3-1단계, 서버 PC 전용).

웹앱의 로그인 규칙(auth_logic.py)과 비밀값(.env)을 그 자리에서 읽어 쓴다. 복사해 두지 않는다.
직원 PC에는 비밀값을 두지 않으므로 이 방식은 웹앱 폴더가 있는 PC에서만 된다(3-2단계에서 따로 설계).
"""
from __future__ import annotations

import importlib.util
import platform
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "웹으로 진행 중인 건"


class LoginError(Exception):
    """화면에 그대로 보여 줄 문구."""


class SessionEnded(LoginError):
    """관리자가 계정을 중지했거나 로그인이 만료됨. 다시 로그인해야 한다."""


@lru_cache(maxsize=1)
def _rules():
    path = WEB / "auth_logic.py"
    if not path.exists():
        raise LoginError("이 PC에는 웹앱 로그인 규칙이 없어 로그인할 수 없습니다.")
    spec = importlib.util.spec_from_file_location("ship_web_auth_logic", path)
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module                    # dataclass가 자기 모듈을 찾을 수 있게
    spec.loader.exec_module(module)
    return module


def _settings() -> tuple[str, str, str]:
    from dotenv import dotenv_values
    env = dotenv_values(WEB / ".env")
    return env.get("WEB_AUTH_SECRET") or "", env.get("WEB_MASTER_CODE") or "", (env.get("WEB_TEMP_MASTER_CODE") or "").strip()


@dataclass(frozen=True)
class Session:
    principal: object
    token: str

    @property
    def name(self) -> str:
        return self.principal.name

    def verify(self, conn) -> None:
        """로그인이 아직 유효한지 DB에서 확인한다. 아니면 SessionEnded."""
        secret, master, temp = _settings()
        with conn, conn.cursor() as cur:
            alive = _rules().resolve_token(cur, secret, master, self.token, temp_code=temp)
        if alive is None:
            raise SessionEnded("로그인이 끝났습니다. 직원 코드로 다시 들어와 주세요.")

    def is_leader(self, cur) -> bool:
        """마스터·팀장인지 지금 DB에서 다시 확인한다."""
        return _rules().is_leader(cur, self.principal, lock=True)


def login(conn, code: str) -> Session:
    rules = _rules()
    secret, master, temp = _settings()
    if not secret or not master:
        raise LoginError("서버 설정이 비어 있어 로그인할 수 없습니다. 관리자에게 알려 주세요.")
    try:
        with conn.cursor() as cur:
            principal, token = rules.login(cur, secret, master, code, ip=f"ship:{platform.node()}", user_agent="송장 시스템",
                                           tables=rules.tables_ready(cur), temp_code=temp)
        conn.commit()
        return Session(principal, token)
    except rules.AuthError as e:
        conn.commit()                                  # 틀린 횟수 기록은 남긴다
        raise LoginError(str(e)) from None
    except BaseException:
        conn.rollback()
        raise


def logout(conn, session: Session) -> None:
    with conn, conn.cursor() as cur:
        _rules().logout(cur, _settings()[0], session.token)
