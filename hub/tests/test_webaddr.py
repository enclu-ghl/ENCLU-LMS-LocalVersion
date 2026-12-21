"""웹앱 주소 찾기(AX-20261221-01) — 소스에 주소를 두지 않고 PC 설정에서 찾는다. 실행: py -B -m unittest hub.tests.test_webaddr"""
import unittest

from hub import webaddr as w

URL = "postgresql" + "://app:pw@{}:5432/db"      # 예시 주소는 문서용 대역·가상 이름만 쓴다


class NormalizeTest(unittest.TestCase):
    def test_accepts_what_people_type(self):
        for typed in ("server-pc", "server-pc:8501", "http://server-pc:8501", " http://server-pc:8501/ ",
                      "http://server-pc:8501/?system=uph"):
            self.assertEqual(w.normalize(typed), "http://server-pc:8501", typed)
        self.assertEqual(w.normalize("https://web.example.com"), "https://web.example.com")
        self.assertEqual(w.normalize("https://web.example.com/scm/?system=uph#x"), "https://web.example.com/scm")   # 경로는 남긴다

    def test_rejects_garbage(self):
        for typed in ("", None, "   ", "ftp://server-pc", "file:///c:/x", "a b", "http://", "server-pc:abc", "javascript:alert(1)"):
            self.assertEqual(w.normalize(typed), "", repr(typed))


class ResolveTest(unittest.TestCase):
    def test_priority_env_then_config_then_credentials(self):
        creds = {"DATABASE_URL": URL.format("db-pc")}
        cfg = {"web_base_url": "http://cfg-pc:8501/"}
        self.assertEqual(w.resolve(cfg, creds, {"ENCLU_WEB_BASE_URL": "http://env-pc:9000/"}), "http://env-pc:9000")
        self.assertEqual(w.resolve(cfg, creds, {}), "http://cfg-pc:8501")
        self.assertEqual(w.resolve({}, creds, {}), "http://db-pc:8501")

    def test_boxscm_host_and_env_database_url(self):
        self.assertEqual(w.resolve({}, {"DB_HOST": "db-pc"}, {}), "http://db-pc:8501")
        self.assertEqual(w.resolve({}, {}, {"DATABASE_URL": URL.format("localhost")}, lambda: True),
                         "http://localhost:8501")

    def test_private_and_tailnet_addresses_ok(self):
        for h in (".".join(["10", "0", "0", "5"]), ".".join(["100", "64", "0", "9"]), "pc.tail1234.ts.net"):
            self.assertEqual(w.resolve({}, {"DB_HOST": h}, {}), f"http://{h}:8501", h)

    def test_old_cloud_db_is_not_used_as_web_server(self):
        """예전 클라우드 DB 주소가 남은 PC에서 엉뚱한 외부 주소를 열지 않는다."""
        for h in ("aws-0-x.pooler.example.com", "8.8.8.8"):
            self.assertEqual(w.resolve({}, {"DATABASE_URL": URL.format(h)}, {}), "", h)
        self.assertEqual(w.resolve({}, {"DATABASE_URL": URL.format("db.example.com"), "DB_HOST": "db-pc"}, {}),
                         "http://db-pc:8501")

    def test_local_practice_db_without_web_app_is_not_used(self):
        """연습용 DB만 있는 개발 PC: 이 PC에 웹앱이 없으면 주소를 모르는 것으로 본다."""
        for h in ("localhost", "127.0.0.1"):
            self.assertEqual(w.resolve({}, {"DB_HOST": h}, {}, lambda: False), "", h)
            self.assertEqual(w.resolve({}, {"DB_HOST": h}, {}, lambda: True), f"http://{h}:8501", h)

    def test_nothing_known_or_broken(self):
        self.assertEqual(w.resolve({}, {}, {}), "")
        self.assertEqual(w.resolve({"web_base_url": "ftp://x"}, {"DATABASE_URL": "::::["}, {}), "")


if __name__ == "__main__":
    unittest.main()