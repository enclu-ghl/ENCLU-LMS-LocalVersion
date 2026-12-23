import os
import tempfile
import unittest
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
                    ship_db.load_dongs()
                web.write_text(f"{ship_db.ENV_NAME}=web", encoding="utf-8")
                self.assertEqual(ship_db.database_url(), "web")
                own.write_text(f"{ship_db.ENV_NAME}=own", encoding="utf-8")
                self.assertEqual(ship_db.database_url(), "own")
                os.environ[ship_db.ENV_NAME] = "hub"
                self.assertEqual(ship_db.database_url(), "hub")

    def test_read_only(self):
        with mock.patch("psycopg2.connect") as connect:
            connect.return_value.cursor.return_value.__enter__.return_value.fetchall.return_value = [("가", "A동"), ("나", None)]
            self.assertEqual(ship_db.load_dongs("x"), {"가": "A동"})
        connect.return_value.set_session.assert_called_once_with(readonly=True)


if __name__ == "__main__":
    unittest.main()
