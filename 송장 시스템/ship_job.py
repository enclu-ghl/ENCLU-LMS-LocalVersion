"""묶음 출력·이어 뽑기·한 건 출력 진행 (AX-20261029-01 3단계).

순서는 항상 '기록 넣기(커밋) → 프린터로 보내기 → 보냄 표시'다. 도중에 꺼지면 '보내는 중'으로 남아 확인할 수 있다.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Iterable, Iterator

import psycopg2
from PIL import Image

import ship_box
import ship_store as store
from ship_box import Boxes
from ship_check import to_label
from ship_render import FORMATS, render, render_separator
from ship_store import StoreError

BATCH = 200
PAPERS = ("90x60", "100x80", "100x150")          # A4 용지는 줄 높이 실측과 시험 출력 뒤에 연다
DB_LOST = "DB 연결이 끊겨 멈췄습니다. 마지막으로 제대로 나온 No.를 확인하고 이어 뽑아 주세요."

Send = Callable[[Iterable[Image.Image], str], int]          # (그림들, 문서 이름) → 보낸 장수


class Control:
    """화면에서 누르는 일시정지·중지. 200장 단위 사이에서 듣는다.

    backlog: 프린터 대기열에 남은 작업 수. 종이보다 훨씬 빨리 보내면 중지와 취소 확인이 소용없어지므로,
    앞 작업이 하나만 남을 때까지 기다렸다가 다음 200장을 보낸다.
    """

    def __init__(self):
        self.stopped = threading.Event()
        self.go = threading.Event()
        self.go.set()
        self.backlog: Callable[[], int] = lambda: 0

    def stop(self):
        self.stopped.set()
        self.go.set()

    def keep_going(self) -> bool:
        while not self.stopped.is_set():
            self.go.wait()
            if self.backlog() <= 1:
                break
            self.stopped.wait(0.5)
        return not self.stopped.is_set()


@dataclass
class RunResult:
    sent: int = 0                      # 송장 수
    sheets: int = 0                    # 구분지까지 종이 수
    skipped: list[tuple[str, str]] = field(default_factory=list)      # 보내지 않은 (송장번호, 이유)
    finished: bool = False


def _label_pages(s: store.Saved, item_sort: str, dpi: int, paper: str, today: str, seq: int, count: int, boxes: Boxes) -> list[Image.Image]:
    return render(to_label(s.waybill, today, seq, sort=item_sort, dongs={s.waybill.brand: s.dong}, reprint_count=count, box=boxes.label(s.waybill.items)),
                  dpi, FORMATS[paper])


def run_job(conn, job_id: int, actor: str, dpi: int, send: Send, control: Control | None = None,
            progress: Callable[[int, int], None] = lambda done, total: None, after: int = 0,
            allow: Iterable[str] = (store.READY, store.WAITING), check: Callable[[object], None] = lambda conn: None,
            today: str | None = None, boxes: Boxes | None = None) -> RunResult:
    """after번까지는 제대로 나온 것으로 보고 그다음부터 뽑는다. 전에 시작한 묶음이면 이어 뽑기다.

    뽑는 동안에도 취소·수정될 수 있으므로 200장마다 로그인(check)·이지어드민 상태·송장 내용을 다시 읽는다.
    상태가 allow에 없는 송장은 보내지 않고 이유를 남긴다.
    """
    control, today, result = control or Control(), today or f"{date.today():%Y-%m-%d}", RunResult()
    allow = set(allow)
    try:
        if not store.lock_job(conn, job_id):
            raise StoreError("이 묶음은 다른 곳에서 뽑는 중입니다.")
        try:
            with conn, conn.cursor() as cur:
                job, boxes = store.get_job(cur, job_id), ship_box.load(cur, boxes)
                saved = store.load_saved(cur, job.plan)
                cur.execute("SELECT EXISTS (SELECT 1 FROM ship_print_log WHERE job_id = %s)", (job_id,))
                resume = cur.fetchone()[0]
            if job.kind != "batch" or job.paper not in PAPERS:
                raise StoreError("이 묶음은 이 화면에서 뽑을 수 없습니다.")
            if not 0 <= after <= len(job.plan):
                raise StoreError(f"번호는 0~{len(job.plan)} 사이여야 합니다.")
            store.set_job_status(conn, job_id, "running")
            parts = [saved[no].part for no in job.plan]
            # 등록 묶음끼리 이어서 나오면 묶음마다, 섞여서 나오면 동·판매처가 바뀔 때만 구분지를 넣는다
            by_part = 1 + sum(a != b for a, b in zip(parts, parts[1:])) == len(set(parts))
            place = {no: p if by_part else p[:2] for no, p in zip(job.plan, parts)}
            counts, state = Counter(place.values()), {"prev": place[job.plan[after - 1]] if after else None}

            def pages(got: dict[int, tuple[int, str]]) -> Iterator[Image.Image]:
                for seq in sorted(got):
                    s, here = saved[got[seq][1]], place[got[seq][1]]
                    if here != state["prev"]:
                        state["prev"] = here
                        name = " ".join(x for x in (s.when, s.waybill.batch) if x) if by_part else ""
                        yield render_separator(s.dong or "동 미등록", s.waybill.brand, (f"{name} · " if name else "") + f"{counts[here]:,}건", dpi, FORMATS[job.paper])
                    yield from _label_pages(s, job.item_sort, dpi, job.paper, today, seq, 0, boxes)

            progress(after, len(job.plan))
            for start in range(after, len(job.plan), BATCH):
                if not control.keep_going():
                    break
                part = [(n + 1, job.plan[n]) for n in range(start, min(start + BATCH, len(job.plan)))]
                check(conn)
                states = store.current_states(conn, [no for _, no in part])
                good = [(seq, no) for seq, no in part if states[no][0] in allow]
                result.skipped += [(no, states[no][1]) for _, no in part if states[no][0] not in allow]
                got = store.claim(conn, job_id, good, actor, [no for _, no in good if states[no][0] == store.WAITING], resume)
                result.skipped += [(no, "이미 다른 곳에서 뽑았거나 제외됨") for seq, no in good if seq not in got]
                if got:
                    with conn, conn.cursor() as cur:          # 기록을 넣은 뒤에는 내용이 몰래 바뀌지 않으므로 이때 읽는다
                        saved.update(store.load_saved(cur, [no for _, no in got.values()]))
                    result.sheets += send(pages(got), f"송장 {job_id}-{start + 1}")
                    store.mark_sent(conn, [log_id for log_id, _ in got.values()])
                    result.sent += len(got)
                progress(part[-1][0], len(job.plan))
            else:
                result.finished = True
            store.set_job_status(conn, job_id, "done" if result.finished else "stopped")
        except BaseException:
            try:
                store.set_job_status(conn, job_id, "stopped")
            except psycopg2.Error:
                pass                                          # 'running'으로 남아도 목록에서 끊긴 묶음으로 보인다
            raise
        finally:
            try:
                store.unlock_job(conn, job_id)
            except psycopg2.Error:
                pass                                          # 연결이 끊기면 잠금은 저절로 풀린다
    except psycopg2.Error as e:
        raise StoreError(DB_LOST) from e
    return result


def print_one(conn, tracking: str, reason: str | None, printer: str, paper: str, item_sort: str, pc: str, actor: str,
              dpi: int, send: Send, unconfirmed: bool = False, today: str | None = None, boxes: Boxes | None = None) -> int:
    """한 건을 처음 출력하거나 재출력하고 보낸 장수를 돌려준다. 여러 장이면 전부 뽑는다."""
    if paper not in PAPERS:
        raise StoreError("이 용지로는 아직 뽑을 수 없습니다.")
    try:
        job_id, log_id, count = store.claim_one(conn, tracking, reason, printer, paper, item_sort, pc, actor, unconfirmed)
        try:
            with conn, conn.cursor() as cur:
                s, boxes = store.load_saved(cur, [tracking])[tracking], ship_box.load(cur, boxes)
            sheets = send(_label_pages(s, item_sort, dpi, paper, today or f"{date.today():%Y-%m-%d}", 0, count, boxes),
                          f"송장 {job_id}")
            store.mark_sent(conn, [log_id])
            store.set_job_status(conn, job_id, "done")
            return sheets
        except BaseException:
            try:
                store.set_job_status(conn, job_id, "stopped")
            except psycopg2.Error:
                pass
            raise
    except psycopg2.Error as e:
        raise StoreError("DB 연결이 끊겨 멈췄습니다. 라벨이 나왔는지 확인해 주세요.") from e


def print_many(conn, numbers: Iterable[str], reason: str, printer: str, paper: str, item_sort: str, pc: str, actor: str, dpi: int, send: Send,
               control: Control | None = None, progress: Callable[[int, int], None] = lambda done, total: None,
               check: Callable[[object], None] = lambda conn: None, today: str | None = None,
               boxes: Boxes | None = None) -> tuple[int, RunResult]:
    """이미 뽑은 송장 여러 건을 같은 사유로 재출력한다 → (묶음 번호, 결과).

    배송 처리됨·취소·보류처럼 한 건씩 확인해야 하는 송장은 보내지 않고 이유를 남긴다.
    """
    if paper not in PAPERS:
        raise StoreError("이 용지로는 아직 뽑을 수 없습니다.")
    control, today, result = control or Control(), today or f"{date.today():%Y-%m-%d}", RunResult()
    numbers = list(dict.fromkeys(numbers))
    try:
        with conn, conn.cursor() as cur:
            job_id = store.create_job(cur, numbers, printer, paper, item_sort, pc, actor, kind="single")
            boxes = ship_box.load(cur, boxes)
        try:
            progress(0, len(numbers))
            for start in range(0, len(numbers), BATCH):
                if not control.keep_going():
                    break
                part = list(enumerate(numbers[start:start + BATCH], start + 1))
                check(conn)
                states = store.current_states(conn, [no for _, no in part])
                missing = [no for _, no in part if no not in states]
                good = [(seq, no) for seq, no in part if no in states and states[no][0] in (store.READY, store.WAITING)]
                result.skipped += [(no, "저장된 송장이 아님") for no in missing]
                result.skipped += [(no, f"{states[no][1]} (한 건씩 확인)") for _, no in part if no in states and states[no][0] not in (store.READY, store.WAITING)]
                got = store.claim_reprints(conn, job_id, good, reason, actor, [no for _, no in good if states[no][0] == store.WAITING])
                result.skipped += [(no, "아직 뽑은 적이 없거나 제외됨") for seq, no in good if seq not in got]
                if got:
                    with conn, conn.cursor() as cur:
                        saved = store.load_saved(cur, [no for _, no, _ in got.values()])
                    result.sheets += send((page for seq in sorted(got) for page in
                                           _label_pages(saved[got[seq][1]], item_sort, dpi, paper, today, 0, got[seq][2], boxes)), f"송장 재출력 {job_id}-{start + 1}")
                    store.mark_sent(conn, [log_id for log_id, _, _ in got.values()])
                    result.sent += len(got)
                progress(part[-1][0], len(numbers))
            else:
                result.finished = True
            store.set_job_status(conn, job_id, "done" if result.finished else "stopped")
        except BaseException:
            try:
                store.set_job_status(conn, job_id, "stopped")
            except psycopg2.Error:
                pass
            raise
    except psycopg2.Error as e:
        raise StoreError("DB 연결이 끊겨 멈췄습니다. 어디까지 나왔는지 확인한 뒤 나머지만 다시 골라 주세요.") from e
    return job_id, result
