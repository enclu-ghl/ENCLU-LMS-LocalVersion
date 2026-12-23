"""시험용 임시 PostgreSQL. 임시 폴더와 빈 포트를 쓰고 끝나면 지운다. 운영 DB 접속 정보는 읽지 않는다."""
import atexit
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

import psycopg2

BIN = Path(os.environ.get("SHIP_TEST_PG_BIN", r"C:\Program Files\PostgreSQL\16\bin"))
_server = None

# 운영 표 중 송장 시스템이 읽는 것만 흉내 낸다
READ_TABLES = """
CREATE TABLE order_status_log (id bigserial PRIMARY KEY, invoice_no text, status text, cs_status text, is_hold boolean,
                               detected_at timestamptz DEFAULT now());
"""


class _Server:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ship_pg_"))
        self.password = secrets.token_hex(8)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        pw = self.dir / "pw"
        pw.write_text(self.password)
        try:
            self._run("initdb", "-D", str(self.dir / "d"), "-U", "postgres", "-A", "scram-sha-256", f"--pwfile={pw}",
                      "-E", "UTF8", "--no-locale", "-N")
            self._run("pg_ctl", "-D", str(self.dir / "d"), "-w", "-l", str(self.dir / "log"),
                      "-o", f"-p {self.port} -c listen_addresses=127.0.0.1 -c fsync=off", "start")
        except BaseException:
            self.stop()
            raise
        atexit.register(self.stop)

    @staticmethod
    def _run(name, *args):
        subprocess.run([str(BIN / f"{name}.exe"), *args], check=True, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        try:
            self._run("pg_ctl", "-D", str(self.dir / "d"), "-m", "immediate", "-w", "stop")
        except subprocess.SubprocessError:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def connect(self, dbname="postgres"):
        return psycopg2.connect(host="127.0.0.1", port=self.port, user="postgres", password=self.password, dbname=dbname)


def server() -> _Server:
    global _server
    if not (BIN / "initdb.exe").exists():
        raise unittest.SkipTest("PostgreSQL 16 실행 파일이 없어 건너뜀")
    if _server is None:
        _server = _Server()
    return _server


class PgCase(unittest.TestCase):
    """시험마다 새 데이터베이스."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pg = server()

    def setUp(self):
        super().setUp()
        self.db = "t" + secrets.token_hex(6)
        admin = self.pg.connect()
        admin.autocommit = True
        admin.cursor().execute(f"CREATE DATABASE {self.db}")
        admin.close()
        self.conn = self.connect()
        with self.conn, self.conn.cursor() as cur:
            cur.execute(READ_TABLES)

    def connect(self):
        conn = self.pg.connect(self.db)
        self.addCleanup(conn.close)
        return conn

    def query(self, sql, *params):
        with self.conn, self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def run_sql(self, sql, *params):
        with self.conn, self.conn.cursor() as cur:
            cur.execute(sql, params)
