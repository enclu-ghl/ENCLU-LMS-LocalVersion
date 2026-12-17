"""자동 매칭 매크로 실행 기록 (AX-20261217-06).

- 실행마다 `%LOCALAPPDATA%\\ENCLU_SCM\\matching_logs\\matching_<실행ID>.log`(UTF-8, 줄마다 flush)와
  같은 이름의 `.summary.json`(건수 요약)을 남긴다.
- 무엇이 실패해도 매크로를 멈추지 않는다 — 기록은 부가 기능이다. 모든 공개 함수는 예외를 삼키고 False/None을 돌려준다.
- 요약은 임시 파일에 쓴 뒤 교체(os.replace)해서, 강제 종료돼도 마지막으로 저장된 요약은 온전하다.
- 셀레늄을 import하지 않는다(런처·시험에서도 쓴다).
"""
import json
import os
import re
import secrets
import time
from datetime import datetime

RUN_ID_ENV = "MATCHING_RUN_ID"
LOG_DIR_ENV = "MATCHING_LOG_DIR"          # 시험·특수 환경용. 평소엔 비워 둔다
KEEP_DAYS = 30
SCHEMA_VERSION = 1

STATUS_RUNNING = "실행 중"
STATUS_DONE = "정상 완료"
STATUS_STOPPED = "정지"            # 매크로가 스스로 멈춤(안전장치)
STATUS_ERROR = "오류"
STATUS_USER_STOP = "사용자 중지"
STATUS_ABNORMAL = "비정상 종료"    # 요약이 확정되지 않은 채 프로세스가 끝남

_RUN_ID_RE = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{6}$")
_FILE_RE = re.compile(r"^matching_\d{8}_\d{6}_[0-9a-f]{6}\.(log|summary\.json|summary\.json\.tmp)$")

COUNT_FIELDS = (
    ("matching_clicks", "매칭 완료(매칭 버튼 클릭)"),
    ("options_ok", "옵션 매칭 확인"),
    ("options_miss", "옵션 MISS(수동 확인 필요)"),
    ("options_skipped", "옵션 스킵(안정화·더블클릭 실패)"),
    ("seeding_only", "시딩만 있고 본품 없음"),
    ("restarts", "검증 실패 재시작"),
)


def new_run_id(now=None):
    now = now or datetime.now()
    return f"{now:%Y%m%d_%H%M%S}_{secrets.token_hex(3)}"


def valid_run_id(run_id):
    return bool(run_id) and bool(_RUN_ID_RE.match(str(run_id)))


def log_dir():
    """기록 폴더 경로(만들지는 않음). 위치를 정할 수 없으면 None."""
    d = os.environ.get(LOG_DIR_ENV)
    if d:
        return d
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    return os.path.join(base, "ENCLU_SCM", "matching_logs")


def paths_for(run_id, folder=None):
    folder = folder or log_dir()
    if not folder or not valid_run_id(run_id):
        return None, None
    stem = os.path.join(folder, f"matching_{run_id}")
    return stem + ".log", stem + ".summary.json"


def _now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_summary_atomic(path, data):
    """임시 파일 → 교체. 실패하면 기존 요약을 그대로 두고 False."""
    if not path:
        return False
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        return False


def read_summary(path):
    """요약 dict. 없거나 깨졌으면 None."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and "status" in data else None
    except Exception:
        return None


def cleanup_old(folder, keep_days=KEEP_DAYS, exclude=(), now=None):
    """이 프로그램 파일명 패턴만, 수정 시각이 keep_days 넘은 것만 지운다. 지운 개수."""
    removed = 0
    if not folder or not os.path.isdir(folder):
        return 0
    limit = (now or time.time()) - keep_days * 86400
    keep = {os.path.normcase(os.path.abspath(p)) for p in exclude if p}
    try:
        names = os.listdir(folder)
    except Exception:
        return 0
    for name in names:
        if not _FILE_RE.match(name):
            continue
        p = os.path.join(folder, name)
        try:
            if os.path.normcase(os.path.abspath(p)) in keep or not os.path.isfile(p):
                continue
            if os.path.getmtime(p) < limit:
                os.remove(p)
                removed += 1
        except Exception:
            continue
    return removed


def format_summary(s, save_failed=False):
    """사람이 읽는 요약 블록(여러 줄). save_failed: 요약 파일 저장 실패를 함께 알림."""
    if not s:
        return "실행 요약을 읽지 못했습니다."
    lines = [
        "─" * 40,
        f"실행 요약  [{s.get('status', '?')}]" + (f"  {s['reason_detail']}" if s.get("reason_detail") else ""),
        f"  시작 {_hm(s.get('started_at'))}  ·  끝 {_hm(s.get('ended_at')) if s.get('ended_at') else '-'}"
        f"  ·  마지막 저장 {_hm(s.get('updated_at'))}",
    ]
    for key, label in COUNT_FIELDS:
        lines.append(f"  {label}: {s.get(key, 0)}")
    if s.get("status") in (STATUS_USER_STOP, STATUS_ABNORMAL):
        lines.append("  ※ 마지막 저장 이후 진행분은 빠졌을 수 있습니다. 화면에서 마지막 건을 확인하세요.")
    if s.get("options_miss"):
        lines.append("  ※ MISS 옵션은 로그 파일의 [MISS] 줄을 보고 화면에서 직접 확인하세요.")
    if save_failed or s.get("_save_failed"):
        lines.append("  ⚠ 요약 파일 저장 실패 — 파일에 남은 요약은 최신이 아닐 수 있습니다(위 숫자가 최신).")
    lines.append("─" * 40)
    return "\n".join(lines)


def _hm(iso):
    if not iso:
        return "-"
    try:
        return datetime.fromisoformat(iso).strftime("%m-%d %H:%M:%S")
    except Exception:
        return str(iso)


def finalize_after_exit(path, user_stopped):
    """런처용: 프로세스가 끝난 뒤 요약 확정. 아직 '실행 중'이면 사용자 중지/비정상 종료로 바꾼다.
    이미 끝난 상태(정상 완료·정지·오류)는 건드리지 않는다. 돌려주는 값: 확정된 요약 dict 또는 None(읽기 실패)."""
    s = read_summary(path) if path else None
    if s is None:
        return None
    if s.get("status") == STATUS_RUNNING:
        s["status"] = STATUS_USER_STOP if user_stopped else STATUS_ABNORMAL
        s["reason_detail"] = ("런처에서 중지" if user_stopped
                              else "요약이 확정되기 전에 프로세스가 끝남")
        s["ended_at"] = _now_iso()
        if not write_summary_atomic(path, s):
            s["_save_failed"] = True       # 화면엔 확정값을 보여 주되 파일은 최신이 아님을 알린다
        # 강제 종료된 실행은 자식이 로그 끝 요약을 못 남겼다 → 확정한 이 한 번만 로그에도 붙인다
        if path.endswith(".summary.json"):
            try:
                with open(path[:-len(".summary.json")] + ".log", "a", encoding="utf-8", errors="replace") as f:
                    f.write(format_summary(s) + "\n")
            except Exception:
                pass
    return s


class RunRecorder:
    """매크로 한 번 실행의 로그 파일·건수 요약. 기록 실패는 조용히 무시(ok=False로 남김)."""

    def __init__(self, run_id=None, folder=None):
        rid = run_id if valid_run_id(run_id) else new_run_id()
        self.run_id = rid
        self.folder = folder or log_dir()
        self.ok = True
        self.log_path, self.summary_path = paths_for(rid, self.folder)
        self._log_f = None
        self.data = {
            "schema_version": SCHEMA_VERSION, "run_id": rid,
            "started_at": _now_iso(), "updated_at": _now_iso(), "ended_at": None,
            "status": STATUS_RUNNING, "reason_detail": "",
            **{k: 0 for k, _ in COUNT_FIELDS},
        }
        try:
            if not self.folder:
                raise OSError("기록 폴더 없음")
            os.makedirs(self.folder, exist_ok=True)
            self._log_f = open(self.log_path, "a", encoding="utf-8", errors="replace")
        except Exception:
            self.ok = False
            self._log_f = None
        cleanup_old(self.folder, exclude=(self.log_path, self.summary_path))
        self.save()

    # ── 로그 줄 ──
    def write_line(self, line):
        if self._log_f is None:
            return False
        try:
            self._log_f.write(line.rstrip("\n") + "\n")
            self._log_f.flush()
            return True
        except Exception:
            return False

    # ── 건수 ──
    def bump(self, key, n=1, save=False):
        try:
            self.data[key] = int(self.data.get(key, 0)) + int(n)
            if save:
                self.save()
        except Exception:
            pass

    def save(self):
        try:
            self.data["updated_at"] = _now_iso()
        except Exception:
            pass
        if not self.summary_path:
            self.ok = False
            return False
        ok = write_summary_atomic(self.summary_path, self.data)
        if not ok:
            self.ok = False
        return ok

    def finish(self, status, detail=""):
        """한 번만 확정. 두 번째 호출은 무시(먼저 정해진 사유 유지) → False. 저장까지 성공해야 True."""
        if self.data.get("status") != STATUS_RUNNING:
            return False
        self.data["status"] = status
        self.data["reason_detail"] = detail or ""
        self.data["ended_at"] = _now_iso()
        saved = self.save()
        self.write_line(format_summary(self.data, save_failed=not saved))
        return saved

    def close(self):
        try:
            if self._log_f:
                self._log_f.close()
        except Exception:
            pass
        self._log_f = None
