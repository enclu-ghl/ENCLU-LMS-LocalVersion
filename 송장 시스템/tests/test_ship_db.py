import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import ship_db


class UrlTest(unittest.TestCase):
    def test_order(self):                       # 환경변수(허브) → 이 폴더 .env → 웹앱 .env
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ):
            os.environ.pop(ship_db.ENV_NAME, None)
            own, web = Path(d, "own.env"), Path(d, "web.env")
            with mock.patch.object(ship_db, "ENV_FILES", (own, web)):
                self.assertEqual(ship_db.database_url(), "")
                with self.assertRaises(ship_db.DbError):
                    ship_db.load_maps()
                web.write_text(f"{ship_db.ENV_NAME}=web", encoding="utf-8")
                self.assertEqual(ship_db.database_url(), "web")
                own.write_text(f"{ship_db.ENV_NAME}=own", encoding="utf-8")
                self.assertEqual(ship_db.database_url(), "own")
                os.environ[ship_db.ENV_NAME] = "hub"
                self.assertEqual(ship_db.database_url(), "hub")

    def test_read_only(self):
        with mock.patch("psycopg2.connect") as connect:
            connect.return_value.cursor.return_value.__enter__.return_value.fetchall.side_effect = [
                [("가", "A동"), ("나", None)],
                [("C1", " S ", date(2027, 1, 14)), ("C2", "A-1", date(2027, 1, 15)), ("C3", "A-1", None), ("C3", "A-2", None),
                 ("C4", "", None), (None, "A-3", None)]]
            got = ship_db.load_maps("x")
        self.assertEqual(got, ship_db.Maps({"가": "A동"}, {"C1": "S", "C2": "A-1"}, date(2027, 1, 15)))     # 위치가 둘이면 쓰지 않는다
        connect.return_value.set_session.assert_called_once_with(readonly=True)


if __name__ == "__main__":
    unittest.main()
