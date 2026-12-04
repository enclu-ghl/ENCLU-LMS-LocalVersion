# -*- coding: utf-8 -*-
"""SKU 일별 출고 요약 재계산 시작일 (AX-20261204-01).

주기(.env UPH_SKU_AGG_INTERVAL_SEC)가 재계산 범위(3일)보다 길어도 빈 날이 생기지 않는지 확인한다. DB 미사용.
실행 (저장소 루트에서): py -m unittest discover -s "UPH 시스템/tests" -v
"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="uph_sku_")
os.environ.update({
    "UPH_WATCH_FOLDER": _TMP,
    "UPH_CACHE_DB": os.path.join(_TMP, "cache.sqlite3"),
    "UPH_LOG_FILE": os.path.join(_TMP, "agent.log"),
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import watchdog_agent as wa  # noqa: E402

TODAY = dt.date(2026, 12, 4)


class SkuAggStartTest(unittest.TestCase):
    def test_normal_recent_three_days(self):
        self.assertEqual(wa.sku_agg_start(TODAY, TODAY), TODAY - dt.timedelta(days=3))
        self.assertEqual(wa.sku_agg_start(TODAY, TODAY - dt.timedelta(days=1)), TODAY - dt.timedelta(days=4))

    def test_empty_table(self):
        self.assertEqual(wa.sku_agg_start(TODAY, None), TODAY - dt.timedelta(days=3))

    def test_catch_up_after_long_gap(self):
        # 실제 사고: 11-27까지 요약 후 7일 주기 → 11-24부터 다시 세야 11-28~ 빈 날이 채워진다
        self.assertEqual(wa.sku_agg_start(TODAY, dt.date(2026, 11, 27)), dt.date(2026, 11, 24))

    def test_catch_up_capped(self):
        self.assertEqual(wa.sku_agg_start(TODAY, dt.date(2026, 1, 1)),
                         TODAY - dt.timedelta(days=wa.SKU_AGG_MAX_CATCHUP_DAYS))


class SkuAggLastRunTest(unittest.TestCase):
    """마지막 성공일은 요약 테이블 MAX(work_date)가 아니라 로컬 캐시에 따로 남긴다 (Codex 검토 1).
    11-27 이후 비어 있는데 12-04 행이 먼저 생겨도, 마지막 성공일(11-27) 기준으로 11-24부터 다시 센다."""

    def setUp(self):
        self.conn = wa.init_cache_db()
        self.conn.execute("DELETE FROM agent_state")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_roundtrip_and_overwrite(self):
        self.assertIsNone(wa.sku_agg_last_run(self.conn))
        wa.set_sku_agg_last_run(self.conn, dt.date(2026, 11, 27))
        self.assertEqual(wa.sku_agg_last_run(self.conn), dt.date(2026, 11, 27))
        wa.set_sku_agg_last_run(self.conn, TODAY)
        self.assertEqual(wa.sku_agg_last_run(self.conn), TODAY)

    def test_gap_not_hidden_by_newer_rows(self):
        wa.set_sku_agg_last_run(self.conn, dt.date(2026, 11, 27))
        # 요약 테이블 최신 날짜가 12-04여도(다른 경로로 생긴 행) 기준은 마지막 성공일
        self.assertEqual(wa.sku_agg_start(TODAY, wa.sku_agg_last_run(self.conn)), dt.date(2026, 11, 24))

    def test_bad_value_ignored(self):
        self.conn.execute("INSERT INTO agent_state VALUES ('sku_agg_last_run', 'garbage')")
        self.conn.commit()
        self.assertIsNone(wa.sku_agg_last_run(self.conn))


if __name__ == "__main__":
    unittest.main()
