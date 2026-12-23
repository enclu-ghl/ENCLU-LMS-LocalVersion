import secrets
import unittest
from unittest import mock

import ship_auth
from ship_auth import WEB, LoginError
from tests.temp_pg import PgCase

MIGRATION = WEB.parent / "reports" / "AX-20261208-04" / "migration.sql"


@unittest.skipUnless((WEB / "auth_logic.py").exists() and MIGRATION.exists(), "웹앱 로그인 규칙이 없는 PC")
class AuthTest(PgCase):
    """웹의 실제 로그인 규칙을 임시 DB와 그때그때 만든 코드로 확인한다. 진짜 코드·비밀값은 읽지 않는다."""

    def setUp(self):
        super().setUp()
        self.conn.autocommit = True
        self.conn.cursor().execute(MIGRATION.read_text(encoding="utf-8"))
        self.conn.autocommit = False
        self.rules = ship_auth._rules()
        self.values = secrets.token_hex(32), "M" + secrets.token_hex(8), ""
        p = mock.patch("ship_auth._settings", lambda: self.values)
        p.start()
        self.addCleanup(p.stop)
        with self.conn, self.conn.cursor() as cur:
            self.code = self.rules.generate_code()
            self.rules.create_account(cur, self.values[0], self.values[1], "시험", "시험 직원", custom_code=self.code)

    def leader(self, session):
        with self.conn, self.conn.cursor() as cur:
            return session.is_leader(cur)

    def test_staff_and_logout(self):
        s = ship_auth.login(self.conn, self.code)
        self.assertEqual((s.name, self.leader(s)), ("시험 직원", False))
        self.assertEqual(self.query("SELECT count(*) FROM auth_device WHERE revoked_at IS NULL"), [(1,)])
        ship_auth.logout(self.conn, s)
        self.assertEqual(self.query("SELECT count(*) FROM auth_device WHERE revoked_at IS NULL"), [(0,)])

    def test_master_is_leader(self):
        self.assertTrue(self.leader(ship_auth.login(self.conn, self.values[1])))

    def test_wrong_code_is_counted_then_blocked(self):
        for n in range(1, 6):
            with self.assertRaises(LoginError):
                ship_auth.login(self.conn, "ZZZZZZ")
            self.assertEqual(self.query("SELECT count(*) FROM auth_login_fail"), [(n,)])
        with self.assertRaises(LoginError):                       # 5번 틀리면 맞는 코드도 잠시 막힌다
            ship_auth.login(self.conn, self.code)

    def test_verify(self):
        s = ship_auth.login(self.conn, self.code)
        s.verify(self.conn)
        self.run_sql("UPDATE auth_account SET is_active = false")
        with self.assertRaises(ship_auth.SessionEnded):
            s.verify(self.conn)
        self.run_sql("UPDATE auth_account SET is_active = true")
        s.verify(self.conn)
        self.run_sql("UPDATE auth_device SET revoked_at = now()")
        with self.assertRaises(ship_auth.SessionEnded):
            s.verify(self.conn)

    def test_no_settings(self):
        self.values = "", "", ""
        with self.assertRaisesRegex(LoginError, "서버 설정"):
            ship_auth.login(self.conn, self.code)


if __name__ == "__main__":
    unittest.main()
