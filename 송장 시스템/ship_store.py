"""송장 저장·출력 기록 (AX-20261029-01 3단계). 화면·프린터와 떨어져 있고, 넘겨받은 연결만 쓴다.

중복 방지의 핵심: 프린터로 보내기 전에 '처음 출력' 기록을 넣고 커밋한다. 송장당 하나만 들어가도록 DB가 막는다.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Iterable, Mapping

from psycopg2.extras import Json, execute_values

from ship_files import BATCHES, Waybill
from ship_items import known_sort, natural_key, prepare_items
from ship_model import LabelItem, item_mark

RECENT_DAYS = 7                 # 출력 화면에 보일 '아직 안 뽑은 송장'의 기간 (오래된 것은 송장번호로 찾는다)
LOG_DAYS = 30                   # 기록 화면에 보일 재출력 기간
JOB_LOCK = 20261029             # 묶음 하나를 두 곳에서 동시에 뽑지 못하게 하는 잠금 번호

READY, WAITING, CHECK, STOP = "출력 가능", "이지어드민 확인 전", "확인 필요", "출력 막음"


class StoreError(Exception):
    """화면에 그대로 보여 줄 문구."""


# ── 저장 ──
@dataclass
class SaveResult:
    new: int = 0
    same: int = 0
    updated: int = 0
    conflicts: list[str] = field(default_factory=list)      # 이미 뽑았는데 내용이 달라진 송장 (덮어쓰지 않음)
    changes: dict[str, str] = field(default_factory=dict)   # conflicts의 바뀐 내용


def content_hash(w: Waybill, dong: str) -> str:
    body = [w.brand, dong, w.market, w.service, w.region, w.orders, w.cart_nos[:1],
            [(i.location, i.name, i.option_code, i.qty, i.is_gift) for i in w.items]]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()


def _event(cur, kind: str, actor: str, tracking: str | None = None, **detail) -> None:
    cur.execute("INSERT INTO ship_event (kind, tracking_no, detail, actor) VALUES (%s, %s, %s, %s)",
                (kind, tracking, Json(detail), actor))


def _put_lines(cur, waybills: Iterable[Waybill]) -> None:
    execute_values(cur, "INSERT INTO ship_waybill_line (tracking_no, line_no, location, name, option_code, qty, is_gift) VALUES %s",
                   [(w.tracking_no, n, i.location, i.name, i.option_code, i.qty, i.is_gift)
                    for w in waybills for n, i in enumerate(w.items, 1)], page_size=2000)


def save(conn, waybills: list[Waybill], dongs: Mapping[str, str], actor: str,
         overwrite: Iterable[str] = ()) -> SaveResult:
    """막음이 없는 송장만 넘긴다. 이미 뽑은 송장의 내용이 달라졌으면 overwrite에 있을 때만 바꾼다."""
    result, allowed = SaveResult(), set(overwrite)
    by_no = {w.tracking_no: w for w in sorted(waybills, key=lambda w: w.tracking_no)}
    if len(by_no) != len(waybills):
        raise StoreError("같은 송장번호가 두 번 들어 있습니다.")
    dong = {no: dongs.get(w.brand, "") for no, w in by_no.items()}
    hashes = {no: content_hash(w, dong[no]) for no, w in by_no.items()}
    with conn, conn.cursor() as cur:
        added = {r[0] for r in execute_values(
            cur, "INSERT INTO ship_waybill (tracking_no, brand, dong, market, service, region, orders, cart_no, content_hash, created_by, registered_at, batch) "
                 "VALUES %s ON CONFLICT (tracking_no) DO NOTHING RETURNING tracking_no",
            [(no, w.brand, dong[no], w.market, w.service, w.region, list(w.orders), w.cart_nos[0] if w.cart_nos else "", hashes[no], actor, w.registered, w.batch)
             for no, w in by_no.items()], page_size=1000, fetch=True)}
        _put_lines(cur, [by_no[no] for no in added])
        result.new = len(added)
        cur.execute("SELECT tracking_no, content_hash FROM ship_waybill WHERE tracking_no = ANY(%s) ORDER BY tracking_no FOR UPDATE",
                    ([no for no in by_no if no not in added],))
        old = dict(cur.fetchall())
        rest = [(no, by_no[no].registered, by_no[no].batch) for no in old]
        if rest:                                             # 등록 시간과 묶음 이름은 라벨 내용이 아니므로 따로 채운다. 파일에 없으면 그대로 둔다
            execute_values(cur, "UPDATE ship_waybill w SET registered_at = COALESCE(v.at::timestamp, w.registered_at), batch = COALESCE(NULLIF(v.batch, ''), w.batch) "
                                "FROM (VALUES %s) v (no, at, batch) WHERE w.tracking_no = v.no AND (w.registered_at, w.batch) IS DISTINCT FROM "
                                "(COALESCE(v.at::timestamp, w.registered_at), COALESCE(NULLIF(v.batch, ''), w.batch))", rest, page_size=1000)
        changed = [no for no, h in old.items() if h != hashes[no]]
        result.same = len(old) - len(changed)
        cur.execute("SELECT DISTINCT tracking_no FROM ship_print_log WHERE tracking_no = ANY(%s)", (changed,))
        printed = {r[0] for r in cur.fetchall()}
        result.conflicts = [no for no in changed if no in printed and no not in allowed]
        before = load_saved(cur, result.conflicts)
        result.changes = {no: describe_change(before[no], by_no[no], dong[no]) for no in result.conflicts}
        write = [no for no in changed if no not in result.conflicts]
        for no in write:
            w = by_no[no]
            cur.execute("UPDATE ship_waybill SET brand=%s, dong=%s, market=%s, service=%s, region=%s, orders=%s, cart_no=%s, "
                        "content_hash=%s, updated_at=now(), updated_by=%s WHERE tracking_no=%s",
                        (w.brand, dong[no], w.market, w.service, w.region, list(w.orders), w.cart_nos[0] if w.cart_nos else "",
                         hashes[no], actor, no))
            if no in printed:
                _event(cur, "뽑은 송장 내용 변경", actor, no)
        cur.execute("DELETE FROM ship_waybill_line WHERE tracking_no = ANY(%s)", (write,))
        _put_lines(cur, [by_no[no] for no in write])
        result.updated = len(write)
        _event(cur, "파일 저장", actor, new=result.new, same=result.same, updated=result.updated, conflicts=len(result.conflicts))
    return result


def set_batch(conn, numbers: Iterable[str], name: str, actor: str) -> int:
    """등록 묶음에 이름을 붙인다. 빈 이름이면 지운다."""
    if name and name not in BATCHES:
        raise StoreError(f"모르는 묶음 이름입니다: {name}")
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE ship_waybill SET batch = %s WHERE tracking_no = ANY(%s) AND batch <> %s", (name, list(numbers), name))
        n = cur.rowcount
        if n:
            _event(cur, "묶음 이름", actor, name=name, count=n)
    return n


def describe_change(old: Saved, new: Waybill, dong: str) -> str:
    """바뀐 점을 '예전 → 지금'으로 적는다."""
    w, out = old.waybill, []
    for title, a, b in (("동", old.dong, dong), ("판매처", w.brand, new.brand), ("마켓", w.market, new.market), ("배송", w.service, new.service),
                        ("지역", w.region, new.region), ("주문", ", ".join(w.orders), ", ".join(new.orders)),
                        ("장바구니", "".join(w.cart_nos[:1]), "".join(new.cart_nos[:1]))):
        if a != b:
            out.append(f"{title} {a or '없음'} → {b or '없음'}")
    a, b = ([f"{i.location} {i.name} {i.qty}개{' (사은품)' if i.is_gift else ''}".strip() for i in x.items] for x in (w, new))
    gone, came = list((Counter(a) - Counter(b)).elements()), list((Counter(b) - Counter(a)).elements())
    if gone or came:
        out.append(f"{', '.join(gone) or '없음'} → {', '.join(came) or '없음'}")
    return " / ".join(out) or "상품 순서나 옵션코드"


# ── 읽기 ──
@dataclass
class Saved:
    waybill: Waybill
    dong: str
    created_at: datetime
    excluded: bool
    superseded: bool = False           # 같은 주문번호가 나중에 다른 송장번호로 들어옴 (KSE 재등록 의심)

    @property
    def group(self) -> tuple[str, str]:
        return self.dong, self.waybill.brand

    @property
    def part(self) -> tuple:
        """등록 묶음: KSE에 한 번에 올린 송장들."""
        return *self.group, self.waybill.registered, self.waybill.batch

    @property
    def when(self) -> str:
        return f"{self.waybill.registered:%m-%d %H:%M}" if self.waybill.registered else ""


def _load(cur, where: str, params: tuple) -> dict[str, Saved]:
    cur.execute("SELECT w.tracking_no, w.service, w.region, w.market, w.brand, w.orders, w.cart_no, w.dong, w.created_at, "
                f"w.excluded_at IS NOT NULL, w.registered_at, w.batch FROM ship_waybill w WHERE {where}", params)
    out = {r[0]: Saved(Waybill(r[0], r[1], r[2], r[3], (r[4],), r[4], tuple(r[5]), (r[6],) if r[6] else (), registered=r[10], batch=r[11]), r[7], r[8], r[9])
           for r in cur.fetchall()}
    cur.execute("SELECT tracking_no, location, name, qty, is_gift, option_code FROM ship_waybill_line "
                "WHERE tracking_no = ANY(%s) ORDER BY tracking_no, line_no", (list(out),))
    for no, *item in cur.fetchall():
        out[no].waybill.items.append(LabelItem(*item))
    return out


def load_saved(cur, numbers: Iterable[str]) -> dict[str, Saved]:
    return _load(cur, "w.tracking_no = ANY(%s)", (list(numbers),))


def unprinted(cur, days: int = RECENT_DAYS) -> list[Saved]:
    """최근에 넣었고 아직 처음 출력을 하지 않은 송장."""
    rows = _load(cur, "w.created_at > now() - %s AND w.excluded_at IS NULL AND NOT EXISTS "
                      "(SELECT 1 FROM ship_print_log l WHERE l.tracking_no = w.tracking_no AND l.kind = 'first')",
                 (timedelta(days=days),))
    for no in superseded(cur, rows):
        rows[no].superseded = True
    return list(rows.values())


def superseded(cur, numbers: Iterable[str]) -> set[str]:
    """같은 판매처·주문번호가 더 나중 파일에서 다른 송장번호로 들어온 옛 송장. 같은 파일로 함께 들어온 것은 분리 배송으로 본다."""
    cur.execute("""WITH o AS (SELECT tracking_no, brand, created_at, unnest(orders) AS ord FROM ship_waybill
                              WHERE excluded_at IS NULL AND created_at > now() - interval '60 days')
                   SELECT DISTINCT a.tracking_no FROM o a JOIN o b ON b.ord = a.ord AND b.brand = a.brand
                    AND b.created_at > a.created_at WHERE a.tracking_no = ANY(%s)""", (list(numbers),))
    return {r[0] for r in cur.fetchall()}


def main_items(s: Saved) -> list[LabelItem]:
    """사은품·샘플을 뺀 본품 줄."""
    return [i for i in s.waybill.items if not item_mark(i)[0]]


def main_qty(s: Saved) -> int:
    return sum(i.qty for i in main_items(s))


def first_location(s: Saved) -> tuple:
    return min((natural_key(i.location) for i in s.waybill.items), default=natural_key(""))


# 송장이 나오는 순서. 화면에 보일 이름과 기준. 수량은 사은품·샘플을 빼고 센다(넣으면 대부분 2개 이상이 된다).
ORDERS: dict[str, tuple[str, Callable[[Saved], object]]] = {
    "single": ("단품 먼저", lambda s: s.waybill.is_combined),
    "combined": ("합포 먼저", lambda s: not s.waybill.is_combined),
    "multi": ("2개 이상 먼저", lambda s: main_qty(s) < 2),
    "one": ("1개짜리 먼저", lambda s: main_qty(s) >= 2),
    "location": ("로케이션순", first_location),
    "product": ("같은 상품끼리", lambda s: sorted(natural_key(i.option_code or i.name) for i in main_items(s))),
    "qty": ("수량 많은 순", lambda s: -main_qty(s)),
    "kinds": ("상품 종류 많은 순", lambda s: -len({i.option_code or i.name for i in main_items(s)})),
    "service": ("배송·지역별", lambda s: (s.waybill.service, s.waybill.region)),
    "batch": ("등록 묶음별", lambda s: (s.waybill.registered or datetime.max, s.waybill.batch)),
    "order": ("주문번호순", lambda s: natural_key(s.waybill.orders[0] if s.waybill.orders else "")),
}
DEFAULT_ORDER = ("single", "location")


def sort_for_print(rows: Iterable[Saved], order: Iterable[str] = DEFAULT_ORDER) -> list[Saved]:
    """동 → 판매처 → order의 1·2·3순위 → 로케이션 → 송장번호. 동과 판매처는 구분지로 나누므로 섞지 않는다."""
    keys = [ORDERS[k][1] for k in order]
    return sorted(rows, key=lambda s: (natural_key(s.dong), natural_key(s.waybill.brand), *(k(s) for k in keys), first_location(s), s.waybill.tracking_no))


# ── 이지어드민 상태 ──
def judge(statuses: Iterable[str | None], hold: bool, shipped: bool) -> tuple[str, str]:
    """(출력 가능 여부, 이유). 송장에 묶인 모든 줄의 CS 상태로 정한다. 모르는 값은 확인 필요."""
    kinds = {(s or "").strip() for s in statuses}
    if not kinds:
        return WAITING, "이지어드민 자료에 아직 없음"
    full = {s for s in kinds if "전체 취소" in s or s.startswith("취소")}
    if full == kinds:
        return STOP, "전체 취소"
    if hold:
        return STOP, "보류"
    if shipped:
        return CHECK, "이미 배송 처리됨"
    odd = kinds - {"정상"}
    if odd:
        return CHECK, " · ".join(sorted(s or "CS 상태 없음" for s in odd))
    return READY, ""


def wms_states(cur, numbers: Iterable[str]) -> dict[str, tuple[str, str]]:
    """order_status_log(UPH 수집 자료)에서 상태를 찾는다. 송장번호 색인이 없으므로 날짜로 좁혀 한 번에 읽는다."""
    numbers = list(numbers)
    if not numbers:
        return {}
    cur.execute("SELECT min(created_at) FROM ship_waybill WHERE tracking_no = ANY(%s)", (numbers,))
    since = cur.fetchone()[0]
    if since is None:
        return {no: judge((), False, False) for no in numbers}
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS ship_want (no text PRIMARY KEY) ON COMMIT DROP")
    cur.execute("TRUNCATE ship_want")
    cur.execute("INSERT INTO ship_want SELECT DISTINCT unnest(%s::text[])", (numbers,))
    cur.execute("ANALYZE ship_want")
    cur.execute("SELECT o.invoice_no, array_agg(DISTINCT coalesce(o.cs_status, '')), bool_or(coalesce(o.is_hold, false)), "
                "bool_or(o.status = '배송') FROM order_status_log o JOIN ship_want w ON w.no = o.invoice_no "
                "WHERE o.detected_at > %s GROUP BY 1", (since - timedelta(days=30),))
    found = {no: judge(kinds, hold, shipped) for no, kinds, hold, shipped in cur.fetchall()}
    return {no: found.get(no) or judge((), False, False) for no in numbers}


def state_of(s: Saved, wms: Mapping[str, tuple[str, str]]) -> tuple[str, str]:
    state = wms.get(s.waybill.tracking_no) or judge((), False, False)
    if s.excluded:
        return STOP, "기록 제외됨"
    if s.superseded and state[0] != STOP:
        return STOP, "같은 주문이 새 송장번호로 다시 들어옴"
    return state


def current_states(conn, numbers: Iterable[str]) -> dict[str, tuple[str, str]]:
    """지금 DB 기준의 (출력 가능 여부, 이유). 출력 직전에 쓴다."""
    numbers = list(numbers)
    with conn, conn.cursor() as cur:
        saved, wms, old = load_saved(cur, numbers), wms_states(cur, numbers), superseded(cur, numbers)
    for no in old:
        saved[no].superseded = True
    return {no: state_of(s, wms) for no, s in saved.items()}


# ── 묶음 ──
@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    plan: tuple[str, ...]
    printer: str
    paper: str
    item_sort: str
    pc: str
    actor: str
    status: str
    started_at: datetime


_JOB = "SELECT id, kind, plan, printer, paper, item_sort, pc, actor, status, started_at FROM ship_print_job "


def _job(row) -> Job:
    return Job(row[0], row[1], tuple(row[2]), *row[3:])


def create_job(cur, plan: Iterable[str], printer: str, paper: str, item_sort: str, pc: str, actor: str, kind: str = "batch") -> int:
    plan = list(plan)
    if not plan:
        raise StoreError("뽑을 송장이 없습니다.")
    if len(set(plan)) != len(plan):
        raise StoreError("같은 송장이 묶음에 두 번 들어 있습니다.")
    if not known_sort(item_sort):
        raise StoreError(f"모르는 정렬입니다: {item_sort}")
    cur.execute("INSERT INTO ship_print_job (kind, plan, printer, paper, item_sort, pc, actor) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (kind, plan, printer, paper, item_sort, pc, actor))
    return cur.fetchone()[0]


def get_job(cur, job_id: int) -> Job:
    cur.execute(_JOB + "WHERE id = %s", (job_id,))
    row = cur.fetchone()
    if not row:
        raise StoreError(f"묶음 {job_id}번이 없습니다.")
    return _job(row)


def recent_jobs(cur, limit: int = 30) -> list[tuple[Job, int, int]]:
    """(묶음, 프린터로 보낸 송장 수, 보내다 끊겨 확실하지 않은 송장 수). 끝나지 않은 것이 먼저."""
    cur.execute("SELECT j.*, (SELECT count(DISTINCT tracking_no) FROM ship_print_log l WHERE l.job_id = j.id AND l.status = 'sent'), "
                "(SELECT count(DISTINCT tracking_no) FROM ship_print_log l WHERE l.job_id = j.id AND l.status = 'sending' AND NOT EXISTS "
                " (SELECT 1 FROM ship_print_log x WHERE x.job_id = j.id AND x.tracking_no = l.tracking_no AND x.status = 'sent' AND x.id > l.id)) "
                f"FROM ({_JOB} WHERE kind = 'batch' ORDER BY status = 'done', id DESC LIMIT %s) j", (limit,))
    return [(_job(r[:10]), r[10], r[11]) for r in cur.fetchall()]


def lock_job(conn, job_id: int) -> bool:
    """연결이 살아 있는 동안만 유지된다. 프로그램이 꺼지면 저절로 풀린다."""
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s, %s)", (JOB_LOCK, job_id))
        return cur.fetchone()[0]


def unlock_job(conn, job_id: int) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s, %s)", (JOB_LOCK, job_id))


def set_job_status(conn, job_id: int, status: str) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE ship_print_job SET status = %s, ended_at = CASE WHEN %s = 'running' THEN NULL ELSE now() END WHERE id = %s",
                    (status, status, job_id))


def claim(conn, job_id: int, wanted: list[tuple[int, str]], actor: str, unconfirmed: Iterable[str] = (),
          resume: bool = False) -> dict[int, tuple[int, str]]:
    """보내기 직전에 기록을 넣고 커밋한다. {순번: (기록 번호, 송장번호)} — 여기 없는 송장은 보내면 안 된다.

    다른 곳에서 이미 뽑았거나 제외된 송장은 빠진다. resume이면 이 묶음이 뽑았던 송장을 '이어 뽑기'로 다시 넣는다.
    """
    wanted = sorted(wanted, key=lambda x: x[1])                 # 두 PC가 같은 순서로 잡아야 서로 기다리다 멈추지 않는다
    marks = set(unconfirmed)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT tracking_no FROM ship_waybill WHERE tracking_no = ANY(%s) AND excluded_at IS NULL "
                    "ORDER BY tracking_no FOR SHARE", ([no for _, no in wanted],))
        alive = {r[0] for r in cur.fetchall()}
        rows = [(no, job_id, seq, "first", no in marks, actor) for seq, no in wanted if no in alive]
        sql = "INSERT INTO ship_print_log (tracking_no, job_id, seq, kind, unconfirmed, actor) VALUES %s "
        got = execute_values(cur, sql + "ON CONFLICT (tracking_no) WHERE kind = 'first' DO NOTHING RETURNING seq, id, tracking_no",
                             rows, page_size=1000, fetch=True) if rows else []
        if resume:
            done = {seq for seq, _, _ in got}
            cur.execute("SELECT tracking_no FROM ship_print_log WHERE job_id = %s AND kind = 'first' AND tracking_no = ANY(%s)",
                        (job_id, [r[0] for r in rows if r[2] not in done]))
            mine = {r[0] for r in cur.fetchall()}
            again = [(no, job, seq, "resume", mark, who) for no, job, seq, _, mark, who in rows if seq not in done and no in mine]
            if again:
                got += execute_values(cur, sql + "RETURNING seq, id, tracking_no", again, page_size=1000, fetch=True)
    return {seq: (log_id, no) for seq, log_id, no in got}


def mark_sent(conn, log_ids: Iterable[int]) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE ship_print_log SET status = 'sent', sent_at = now() WHERE id = ANY(%s)", (list(log_ids),))


# ── 한 건씩 (재출력) ──
@dataclass(frozen=True)
class PrintLog:
    at: datetime
    kind: str
    reason: str | None
    counted: bool
    status: str
    actor: str
    pc: str


def history(cur, tracking: str) -> list[PrintLog]:
    cur.execute("SELECT l.created_at, l.kind, l.reason, l.counted, l.status, l.actor, j.pc FROM ship_print_log l "
                "JOIN ship_print_job j ON j.id = l.job_id WHERE l.tracking_no = %s ORDER BY l.id", (tracking,))
    return [PrintLog(*r) for r in cur.fetchall()]


def reprints(cur, days: int = LOG_DAYS, limit: int = 3000) -> list[tuple]:
    """(시각, 송장번호, 동, 판매처, 사유, 횟수 포함, 사람, PC) 최근 것부터."""
    cur.execute("SELECT l.created_at, l.tracking_no, w.dong, w.brand, l.reason, l.counted, l.actor, j.pc FROM ship_print_log l "
                "JOIN ship_waybill w USING (tracking_no) JOIN ship_print_job j ON j.id = l.job_id "
                "WHERE l.kind = 'reprint' AND l.created_at > now() - %s ORDER BY l.id DESC LIMIT %s", (timedelta(days=days), limit))
    return cur.fetchall()


def reasons(cur) -> list[tuple[str, bool]]:
    cur.execute("SELECT reason, counted FROM ship_reprint_reason WHERE active ORDER BY sort_no, reason")
    return cur.fetchall()


def claim_one(conn, tracking: str, reason: str | None, printer: str, paper: str, item_sort: str, pc: str, actor: str,
              unconfirmed: bool = False) -> tuple[int, int, int]:
    """한 건 출력 기록을 넣는다 → (묶음 번호, 기록 번호, 라벨에 찍을 재출력 횟수).

    처음 뽑는 송장이면 reason은 None, 이미 뽑은 송장이면 사유가 있어야 한다.
    """
    with conn, conn.cursor() as cur:
        cur.execute("SELECT excluded_at IS NOT NULL FROM ship_waybill WHERE tracking_no = %s FOR UPDATE", (tracking,))
        row = cur.fetchone()
        if not row:
            raise StoreError("저장된 송장이 아닙니다.")
        if row[0]:
            raise StoreError("기록에서 제외된 송장이라 뽑을 수 없습니다.")
        cur.execute("SELECT count(*), count(*) FILTER (WHERE counted) FROM ship_print_log WHERE tracking_no = %s", (tracking,))
        printed, count = cur.fetchone()
        counted = False
        if printed and not reason:
            raise StoreError("이미 뽑은 송장입니다. 재출력 사유를 골라 주세요.")
        if not printed and reason:
            raise StoreError("아직 뽑지 않은 송장입니다. 처음 출력으로 뽑아 주세요.")
        if reason:
            cur.execute("SELECT counted FROM ship_reprint_reason WHERE reason = %s AND active", (reason,))
            found = cur.fetchone()
            if not found:
                raise StoreError("쓸 수 없는 재출력 사유입니다.")
            counted = found[0]
        job_id = create_job(cur, [tracking], printer, paper, item_sort, pc, actor, kind="single")
        cur.execute("INSERT INTO ship_print_log (tracking_no, job_id, seq, kind, reason, counted, unconfirmed, actor) "
                    "VALUES (%s, %s, 1, %s, %s, %s, %s, %s) RETURNING id",
                    (tracking, job_id, "reprint" if reason else "first", reason, counted, unconfirmed, actor))
        return job_id, cur.fetchone()[0], count + counted


def find(cur, text: str, limit: int = 50) -> list[str]:
    """송장번호·주문번호·장바구니번호가 똑같은 송장번호들. 최근 것부터."""
    cur.execute("SELECT tracking_no FROM ship_waybill WHERE tracking_no = %s OR cart_no = %s OR %s = ANY(orders) ORDER BY created_at DESC, tracking_no LIMIT %s", (text, text, text, limit))
    return [r[0] for r in cur.fetchall()]


def print_counts(cur, numbers: Iterable[str]) -> dict[str, tuple[int, int]]:
    """{송장번호: (지난 출력 수, 횟수에 세는 재출력 수)}. 뽑은 적 없으면 없다."""
    cur.execute("SELECT tracking_no, count(*), count(*) FILTER (WHERE counted) FROM ship_print_log WHERE tracking_no = ANY(%s) GROUP BY 1", (list(numbers),))
    return {no: (n, counted) for no, n, counted in cur.fetchall()}


def claim_reprints(conn, job_id: int, wanted: list[tuple[int, str]], reason: str, actor: str,
                   unconfirmed: Iterable[str] = ()) -> dict[int, tuple[int, str, int]]:
    """여러 건 재출력 기록을 한 번에 넣는다. {순번: (기록 번호, 송장번호, 라벨에 찍을 횟수)}. 뽑은 적 없거나 제외된 송장은 빠진다."""
    marks = set(unconfirmed)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT counted FROM ship_reprint_reason WHERE reason = %s AND active", (reason,))
        found = cur.fetchone()
        if not found:
            raise StoreError("쓸 수 없는 재출력 사유입니다.")
        cur.execute("SELECT tracking_no FROM ship_waybill WHERE tracking_no = ANY(%s) AND excluded_at IS NULL ORDER BY tracking_no FOR UPDATE",
                    ([no for _, no in wanted],))
        alive, counts = {r[0] for r in cur.fetchall()}, print_counts(cur, [no for _, no in wanted])
        rows = [(no, job_id, seq, "reprint", reason, found[0], no in marks, actor) for seq, no in wanted if no in alive and no in counts]
        got = execute_values(cur, "INSERT INTO ship_print_log (tracking_no, job_id, seq, kind, reason, counted, unconfirmed, actor) VALUES %s "
                                  "RETURNING seq, id, tracking_no", rows, page_size=1000, fetch=True) if rows else []
    return {seq: (log_id, no, counts[no][1] + found[0]) for seq, log_id, no in got}


# ── 기록 제외 (마스터·팀장) ──
def set_excluded(conn, tracking: str, excluded: bool, actor: str, note: str, allowed: Callable[[object], bool]) -> None:
    with conn, conn.cursor() as cur:
        if not allowed(cur):                                  # 화면이 아니라 저장하는 순간 DB에서 권한을 다시 본다
            raise StoreError("기록 제외는 마스터와 팀장만 할 수 있습니다.")
        cur.execute("UPDATE ship_waybill SET excluded_at = CASE WHEN %s THEN now() END, excluded_by = CASE WHEN %s THEN %s END "
                    "WHERE tracking_no = %s AND (excluded_at IS NOT NULL) <> %s", (excluded, excluded, actor, tracking, excluded))
        if not cur.rowcount:
            raise StoreError("송장이 없거나 이미 바뀌어 있습니다.")
        _event(cur, "기록 제외" if excluded else "제외 되돌리기", actor, tracking, note=note)


def group_counts(rows: Iterable[Saved]) -> Counter:
    return Counter(s.group for s in rows)


def label_items(s: Saved, item_sort: str) -> tuple[LabelItem, ...]:
    return prepare_items(s.waybill.items, item_sort)
