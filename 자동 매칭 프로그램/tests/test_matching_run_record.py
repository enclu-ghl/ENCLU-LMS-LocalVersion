"""자동 매칭 실행 기록 (AX-20261217-06) — 셀레늄·이지어드민·DB 없이.

실행: 자동 매칭 프로그램 폴더에서  py -3 -B -m unittest discover -s tests -v
"""
import json
import os
import pathlib
import queue
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matching_run_record as rr  # noqa: E402


class TmpDirCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = self._td.name
        self._env = mock.patch.dict(os.environ, {rr.LOG_DIR_ENV: self.dir})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._td.cleanup()


class RecorderTest(TmpDirCase):
    def test_counts_saved_and_finish_once(self):
        r = rr.RunRecorder()
        self.assertTrue(r.ok)
        r.bump("matching_clicks", save=True)
        r.bump("options_ok"); r.bump("options_ok"); r.bump("options_miss", save=True)
        s = rr.read_summary(r.summary_path)
        self.assertEqual((s["status"], s["matching_clicks"], s["options_ok"], s["options_miss"]),
                         (rr.STATUS_RUNNING, 1, 2, 1))
        self.assertTrue(r.finish(rr.STATUS_STOPPED, "🛑 MISS 누적"))
        self.assertFalse(r.finish(rr.STATUS_DONE))            # 먼저 정해진 사유 유지
        s = rr.read_summary(r.summary_path)
        self.assertEqual((s["status"], s["reason_detail"]), (rr.STATUS_STOPPED, "🛑 MISS 누적"))
        self.assertIsNotNone(s["ended_at"])
        r.write_line("[10:00:00] 한글 줄 ✅")
        r.close()
        text = pathlib.Path(r.log_path).read_text(encoding="utf-8")
        self.assertIn("실행 요약  [정지]", text)              # 끝에 사람이 읽는 요약
        self.assertIn("한글 줄 ✅", text)

    def test_run_id_from_launcher_used_and_bad_id_replaced(self):
        good = rr.new_run_id()
        self.assertEqual(rr.RunRecorder(good).run_id, good)
        bad = rr.RunRecorder("..\\..\\evil")
        self.assertTrue(rr.valid_run_id(bad.run_id))
        self.assertTrue(pathlib.Path(bad.summary_path).parent.samefile(self.dir))

    def test_same_second_runs_do_not_collide(self):
        ids = {rr.new_run_id() for _ in range(50)}
        self.assertEqual(len(ids), 50)

    def test_no_folder_never_raises(self):
        with mock.patch.dict(os.environ, {rr.LOG_DIR_ENV: "", "LOCALAPPDATA": ""}):
            r = rr.RunRecorder()
            self.assertFalse(r.ok)
            r.bump("options_ok", save=True)
            self.assertFalse(r.write_line("x"))
            self.assertFalse(r.finish(rr.STATUS_DONE))       # 저장 못 했으니 성공으로 알리지 않는다
            r.close()

    def test_finish_save_failure_reported(self):
        r = rr.RunRecorder()
        r.bump("matching_clicks", save=True)
        with mock.patch.object(rr.os, "replace", side_effect=OSError("locked")):
            self.assertFalse(r.finish(rr.STATUS_DONE))
        r.close()
        self.assertIn("요약 파일 저장 실패", pathlib.Path(r.log_path).read_text(encoding="utf-8"))
        self.assertEqual(rr.read_summary(r.summary_path)["status"], rr.STATUS_RUNNING)   # 파일은 이전 것 그대로

    def test_replace_failure_keeps_previous_summary(self):
        r = rr.RunRecorder()
        r.bump("matching_clicks", save=True)
        with mock.patch.object(rr.os, "replace", side_effect=OSError("locked")):
            r.bump("matching_clicks", save=True)
        self.assertEqual(rr.read_summary(r.summary_path)["matching_clicks"], 1)
        self.assertFalse(os.path.exists(r.summary_path + ".tmp"))
        r.close()

    def test_corrupt_summary_reads_none(self):
        p = os.path.join(self.dir, f"matching_{rr.new_run_id()}.summary.json")
        pathlib.Path(p).write_text("{깨짐", encoding="utf-8")
        self.assertIsNone(rr.read_summary(p))
        self.assertIsNone(rr.finalize_after_exit(p, True))


class CleanupTest(TmpDirCase):
    def test_only_old_own_files_removed(self):
        old = time.time() - 31 * 86400
        own_old = os.path.join(self.dir, "matching_20261101_090000_abcdef.log")
        own_old_sum = os.path.join(self.dir, "matching_20261101_090000_abcdef.summary.json")
        own_new = os.path.join(self.dir, "matching_20261216_090000_abcdef.log")
        other_old = os.path.join(self.dir, "메모.txt")
        current = os.path.join(self.dir, "matching_20261102_090000_123456.log")
        for p in (own_old, own_old_sum, own_new, other_old, current):
            pathlib.Path(p).write_text("x", encoding="utf-8")
        for p in (own_old, own_old_sum, other_old, current):
            os.utime(p, (old, old))
        n = rr.cleanup_old(self.dir, exclude=(current,))
        self.assertEqual(n, 2)
        self.assertFalse(os.path.exists(own_old))
        self.assertTrue(all(os.path.exists(p) for p in (own_new, other_old, current)))

    def test_missing_folder(self):
        self.assertEqual(rr.cleanup_old(os.path.join(self.dir, "없음")), 0)


class FinalizeTest(TmpDirCase):
    def _running(self):
        r = rr.RunRecorder(); r.bump("matching_clicks", save=True); r.close()
        return r.summary_path

    def test_user_stop(self):
        s = rr.finalize_after_exit(self._running(), True)
        self.assertEqual((s["status"], s["matching_clicks"]), (rr.STATUS_USER_STOP, 1))
        self.assertIn("빠졌을 수 있습니다", rr.format_summary(s))

    def test_abnormal(self):
        p = self._running()
        self.assertEqual(rr.finalize_after_exit(p, False)["status"], rr.STATUS_ABNORMAL)
        self.assertEqual(rr.read_summary(p)["status"], rr.STATUS_ABNORMAL)   # 파일에도 확정

    def test_forced_stop_summary_appended_to_log_once(self):
        p = self._running()
        log_p = p[:-len(".summary.json")] + ".log"
        rr.finalize_after_exit(p, True)
        rr.finalize_after_exit(p, True)                   # 두 번째는 이미 확정 → 다시 붙이지 않음
        text = pathlib.Path(log_p).read_text(encoding="utf-8")
        self.assertEqual(text.count("실행 요약  [사용자 중지]"), 1)

    def test_finalize_save_failure_flagged(self):
        p = self._running()
        with mock.patch.object(rr.os, "replace", side_effect=OSError("locked")):
            s = rr.finalize_after_exit(p, True)
        self.assertTrue(s["_save_failed"])
        self.assertIn("요약 파일 저장 실패", rr.format_summary(s))
        self.assertEqual(rr.read_summary(p)["status"], rr.STATUS_RUNNING)

    def test_finished_run_not_overwritten_by_late_stop(self):
        r = rr.RunRecorder(); r.finish(rr.STATUS_DONE); r.close()
        self.assertEqual(rr.finalize_after_exit(r.summary_path, True)["status"], rr.STATUS_DONE)

    def test_format_lists_every_count(self):
        text = rr.format_summary(rr.RunRecorder().data)
        for _, label in rr.COUNT_FIELDS:
            self.assertIn(label, text)
        self.assertEqual(rr.format_summary(None), "실행 요약을 읽지 못했습니다.")


class MacroLogTest(TmpDirCase):
    def test_log_writes_file_even_without_stdout(self):
        try:
            import matching_macro as mm
        except Exception as e:                       # 셀레늄 없는 PC
            self.skipTest(f"matching_macro import 불가: {e}")
        rec = rr.RunRecorder()
        with mock.patch.object(mm, "REC", rec), mock.patch.object(sys, "stdout", None):
            mm.log("    [MISS] 'ABC-01' 수동 확인 필요")
            mm.log("🛑 같은 옵션에서 진행이 계속 막혀 매크로를 멈춥니다.")
            mm.rec_bump("options_miss", save=True)
            mm.rec_finish("STATUS_STOPPED", mm.LAST_STOP_MSG)
        rec.close()
        text = pathlib.Path(rec.log_path).read_text(encoding="utf-8")
        self.assertIn("[MISS] 'ABC-01'", text)
        s = rr.read_summary(rec.summary_path)
        self.assertEqual((s["status"], s["options_miss"]), (rr.STATUS_STOPPED, 1))
        self.assertTrue(s["reason_detail"].startswith("🛑 같은 옵션"))

    def test_recorder_failure_does_not_break_log(self):
        try:
            import matching_macro as mm
        except Exception as e:
            self.skipTest(f"matching_macro import 불가: {e}")
        broken = mock.Mock()
        broken.write_line.side_effect = RuntimeError("disk")
        broken.bump.side_effect = RuntimeError("disk")
        with mock.patch.object(mm, "REC", broken):
            mm.log("계속 진행")
            mm.rec_bump("options_ok")


# ── 런처: 가짜 자식 프로세스로 정상 종료·중지 경로 ──
FAKE_CHILD = textwrap.dedent("""
    import os, sys, time
    sys.path.insert(0, sys.argv[1])
    import matching_run_record as rr
    r = rr.RunRecorder(os.environ.get(rr.RUN_ID_ENV))
    r.bump("matching_clicks", save=True)
    print("[OK] 1번째 매칭 건 -> 매칭 버튼 클릭 완료", flush=True)
    if sys.argv[2] == "hang":
        time.sleep(60)
    r.finish(rr.STATUS_DONE)
""")


class _FakeRoot:
    def after(self, ms, fn=None, *a):
        if fn:
            fn(*a)


class LauncherTest(TmpDirCase):
    def _app(self, mode):
        import macro_launcher as ml
        script = os.path.join(self.dir, "fake_child.py")
        pathlib.Path(script).write_text(FAKE_CHILD, encoding="utf-8")
        app = ml.MacroLauncherApp.__new__(ml.MacroLauncherApp)
        app.root = _FakeRoot()
        app._log_queue = queue.Queue()
        app._macro_proc = None
        app._running = True
        app._update_buttons = lambda: None
        app._append_log = lambda *a, **k: None
        run = {"id": rr.new_run_id(), "stopped": False}
        app._current_run = run
        patches = [mock.patch.object(ml, "_hub_child", None),
                   mock.patch.object(ml, "PYTHON_EXE", sys.executable),
                   mock.patch.object(ml, "MACRO_FILE", script)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # 가짜 자식은 [python, -u, script] 뒤 인자를 못 받으므로 인자를 env로 대신하지 않고 cmd를 덮는다
        orig_popen = subprocess.Popen

        def popen(cmd, **kw):
            return orig_popen([sys.executable, "-u", script, str(ROOT), mode], **kw)
        p = mock.patch.object(ml.subprocess, "Popen", side_effect=popen)
        p.start(); self.addCleanup(p.stop)
        return app, run

    def _drain(self, app):
        out = []
        while True:
            try:
                out.append(app._log_queue.get_nowait())
            except queue.Empty:
                return "".join(out)

    def test_normal_exit_shows_this_runs_summary(self):
        app, run = self._app("done")
        app._run_macro_thread(run)
        out = self._drain(app)
        self.assertIn("✅ 매크로 정상 종료", out)
        self.assertIn("실행 요약  [정상 완료]", out)
        self.assertIn("매칭 완료(매칭 버튼 클릭): 1", out)
        self.assertFalse(app._running)

    def test_user_stop_after_process_exit(self):
        app, run = self._app("hang")
        t = threading.Thread(target=app._run_macro_thread, args=(run,))
        t.start()
        _, sp = rr.paths_for(run["id"])
        for _ in range(100):                      # 자식이 첫 요약을 쓸 때까지
            s = rr.read_summary(sp)
            if s and s["matching_clicks"] == 1:
                break
            time.sleep(0.1)
        app._stop_macro()
        t.join(30)
        self.assertFalse(t.is_alive())
        out = self._drain(app)
        self.assertIn("프로세스 종료 확인", out)
        self.assertIn("실행 요약  [사용자 중지]", out)
        self.assertEqual(rr.read_summary(sp)["status"], rr.STATUS_USER_STOP)

    def test_failed_kill_keeps_running_state(self):
        app, run = self._app("hang")
        t = threading.Thread(target=app._run_macro_thread, args=(run,))
        t.start()
        for _ in range(100):
            if app._macro_proc is not None:
                break
            time.sleep(0.05)
        import macro_launcher as ml
        logs = []
        app._append_log = lambda text, tag="": logs.append(text)
        real_proc = app._macro_proc
        # taskkill이 실패하고(반환코드 128) 프로세스도 그대로 살아 있는 상황
        with mock.patch.object(ml.subprocess, "run", return_value=mock.Mock(returncode=128)), \
                mock.patch.object(real_proc, "wait", side_effect=subprocess.TimeoutExpired("x", 10)):
            app._stop_macro()
        self.assertTrue(app._running)                    # 시작 버튼이 다시 열리지 않음
        self.assertTrue(any("중지 실패" in x for x in logs))
        self.assertIsNone(real_proc.poll())
        app._stop_macro()                                # 다시 누르면 실제로 멈춤
        t.join(30)
        self.assertFalse(app._running)
        self.assertIn("[사용자 중지]", self._drain(app))

    def test_late_thread_does_not_reset_new_run(self):
        app, run = self._app("done")
        app._current_run = {"id": rr.new_run_id(), "stopped": False}   # 그사이 새 실행 시작
        app._run_macro_thread(run)
        self.assertTrue(app._running)                                    # 새 실행 상태는 그대로


if __name__ == "__main__":
    unittest.main()
