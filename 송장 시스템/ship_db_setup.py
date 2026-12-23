"""송장 프로그램 전용 DB 계정 만들기 — 서버 PC에서 관리자가 한 번만 실행한다.

  py -3 ship_db_setup.py            계정을 만들고 이 폴더의 .env에 접속 정보를 저장
  py -3 ship_db_setup.py --remove   만든 계정과 접속 정보를 지움

권한: sales_channel_dong_mapping 표의 판매처·동 두 열 읽기만. 표와 자료는 바꾸지 않는다.
관리자 비밀번호는 화면에 보이지 않고 저장되지 않는다. 새 계정 이름과 비밀번호는 무작위로 만든다.
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

import psycopg2
from psycopg2 import errors, sql

from ship_db import ENV_NAME, HERE, load_dongs

TABLE = "sales_channel_dong_mapping"


def create(admin: dict, env: Path) -> str:
    """계정을 만들고 권한을 확인한 뒤 .env에 저장한다. 하나라도 어긋나면 되돌린다. 계정 이름을 돌려준다."""
    if env.exists() and ENV_NAME in env.read_text(encoding="utf-8-sig"):
        raise RuntimeError("접속 정보가 이미 있습니다. 새로 만들려면 먼저 --remove를 실행하세요.")
    role, password = f"ship_{secrets.token_hex(4)}", secrets.token_urlsafe(24)
    url = f"postgresql://{role}:{quote(password)}@{admin['host']}:{admin['port']}/{quote(admin['dbname'])}"
    conn = psycopg2.connect(**admin)
    try:
        with conn, conn.cursor() as cur:                          # 전부 되거나 전부 안 되거나
            name = sql.Identifier(role)
            cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE "
                                "NOINHERIT NOREPLICATION CONNECTION LIMIT 20").format(name), (password,))
            cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(name))
            cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(admin["dbname"]), name))
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
            cur.execute(sql.SQL("GRANT SELECT (channel_name, dong) ON {} TO {}").format(sql.Identifier(TABLE), name))
        try:
            verify(url)
            text = env.read_text(encoding="utf-8-sig") if env.exists() else ""
            if text and not text.endswith("\n"):
                text += "\n"
            env.write_text(f"{text}{ENV_NAME}={url}\n", encoding="utf-8")
        except BaseException:
            _drop(conn, role)
            raise
    finally:
        conn.close()
    return role


def verify(url: str) -> None:
    """읽어야 할 것은 읽히고, 나머지는 막히는지 새 계정으로 직접 확인한다."""
    if not load_dongs(url):
        raise RuntimeError("판매처별 동 표가 비어 있거나 읽히지 않습니다.")
    conn = psycopg2.connect(url, connect_timeout=5)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SET default_transaction_read_only = off")    # 읽기 전용 설정이 아니라 권한으로 막히는지 본다
            cur.execute("SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'v', 'm', 'p') AND "
                        "has_table_privilege(c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')")
            extra = cur.fetchall()
            if extra:
                raise RuntimeError(f"다른 표에 권한이 열려 있습니다 ({len(extra)}개).")
            for text in (f"SELECT id FROM {TABLE}", f"UPDATE {TABLE} SET dong = dong", f"DELETE FROM {TABLE}",
                         "CREATE TABLE public.ship_probe (x int)"):
                try:
                    cur.execute(text)
                except errors.InsufficientPrivilege:
                    continue
                raise RuntimeError("허용하지 않은 작업이 막히지 않았습니다.")
    finally:
        conn.close()


def _drop(conn, role: str) -> None:
    conn.rollback()
    with conn, conn.cursor() as cur:
        name = sql.Identifier(role)
        cur.execute(sql.SQL("DROP OWNED BY {}").format(name))         # 이 계정에 준 권한만 거둔다 (가진 표 없음)
        cur.execute(sql.SQL("DROP ROLE {}").format(name))


def remove(admin: dict, env: Path) -> None:
    lines = env.read_text(encoding="utf-8-sig").splitlines() if env.exists() else []
    mine = next((s for s in lines if s.startswith(ENV_NAME + "=")), "")
    role = urlsplit(mine.split("=", 1)[-1]).username or ""
    if not role.startswith("ship_"):                                  # 다른 계정을 지우지 않게
        raise RuntimeError("이 도구로 만든 접속 정보가 없습니다.")
    conn = psycopg2.connect(**admin)
    try:
        _drop(conn, role)
    finally:
        conn.close()
    env.write_text("".join(s + "\n" for s in lines if s != mine), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="송장 프로그램 전용 DB 계정")
    parser.add_argument("--remove", action="store_true", help="만든 계정과 접속 정보를 지움")
    parser.add_argument("--admin", default="postgres", help="관리자 계정 이름")
    args = parser.parse_args()
    from dotenv import dotenv_values
    at = urlsplit(dotenv_values(HERE.parent / "_local_db" / ".env").get("LOCAL_DB_URL") or "")
    if at.hostname not in ("localhost", "127.0.0.1"):
        sys.exit("운영 DB가 있는 서버 PC에서만 실행할 수 있습니다.")
    admin = {"host": at.hostname, "port": at.port or 5432, "dbname": at.path.lstrip("/"), "user": args.admin,
             "password": getpass.getpass(f"PostgreSQL 16 관리자({args.admin}) 비밀번호 (화면에 안 보임): ")}
    try:
        if args.remove:
            remove(admin, HERE / ".env")
            print("계정과 접속 정보를 지웠습니다.")
        else:
            create(admin, HERE / ".env")
            print("완료: 전용 계정을 만들고 권한을 확인했습니다. 접속 정보는 '송장 시스템/.env'에 저장했습니다.")
    except psycopg2.OperationalError:
        sys.exit("연결하지 못했습니다. 관리자 비밀번호를 확인해 주세요. 바뀐 것은 없습니다.")
    except (psycopg2.Error, RuntimeError, OSError) as e:
        sys.exit(f"하지 못했습니다: {type(e).__name__} {e if isinstance(e, RuntimeError) else ''}")


if __name__ == "__main__":
    main()
