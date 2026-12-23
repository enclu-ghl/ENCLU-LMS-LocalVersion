"""송장 시스템 — 로그인·파일·출력·재출력·기록 화면 (AX-20261029-01 3-1단계, 서버 PC 전용).

실행: py -3 ship_main.py
DB 작업과 출력은 화면과 다른 스레드에서 하고, 스레드마다 연결을 새로 연다. 판단은 ship_store·ship_job이 한다.
"""
from __future__ import annotations

import json
import platform
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import ship_auth
import ship_print
import ship_schema
import ship_store as store
from ship_app import COLORS, FONT, OK, WARN, App, BLOCK
from ship_db import DbError, connect
from ship_files import Waybill
from ship_filter import ALL, CHOICES, TEXTS, Filter
from ship_items import DEFAULT_SORT, SORTS, natural_key
from ship_job import PAPERS, Control, print_one, run_job
from ship_render import FORMATS, mm_px, render_separator
from ship_store import CHECK, READY, STOP, WAITING, StoreError

PAPER_FILE = Path(__file__).resolve().parent / "ship_printers.json"        # PC마다 따로, 커밋하지 않음
STATES = (READY, WAITING, CHECK, STOP)
KINDS = {"first": "처음", "resume": "이어 뽑기", "reprint": "재출력"}
JOB_STATES = {"running": "진행 중/끊김", "stopped": "멈춤", "done": "끝"}
ODD_ROWS = 500                  # 막힌 송장 목록에 그릴 최대 줄 수 (수만 줄이면 화면이 멈춘다)
SHOW_ERRORS = (StoreError, DbError, ship_print.PrintError, ship_auth.LoginError)


def load_papers() -> dict[str, str]:
    try:
        return dict(json.loads(PAPER_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def save_paper(printer: str, paper: str) -> None:
    PAPER_FILE.write_text(json.dumps({**load_papers(), printer: paper}, ensure_ascii=False, indent=1), encoding="utf-8")


def open_sender(printer: str, paper: str):
    """프린터를 확인하고 (해상도, 보내기 함수)를 돌려준다. 용지가 맞지 않으면 PrintError."""
    fmt = FORMATS[paper]
    info = ship_print.open_info(printer, fmt.paper_mm)
    ship_print.check_fits(info, (mm_px(fmt.paper_mm[0], info.dpi), mm_px(fmt.paper_mm[1], info.dpi)), mm_px(fmt.margin_mm, info.dpi))
    return info.dpi, lambda pages, name: ship_print.send(printer, pages, name, fmt.paper_mm)


def clean_scan(raw: str) -> str:
    """스캐너 입력 정리. 한글 입력 상태면 K가 ㅏ로 들어온다."""
    text = raw.strip().upper()
    return "K" + text[1:] if text[:1] == "ㅏ" else text


class Main:
    def __init__(self, root):
        self.root = root
        root.title("송장 시스템")
        root.geometry("1320x860")
        root.minsize(1120, 700)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.session = None
        self.q: queue.Queue = queue.Queue()
        self.working = 0
        self.control: Control | None = None            # 출력 중일 때만 있다
        self.screen = 0                                # 로그인이 끝나면 올라간다. 옛 화면 앞으로 온 결과는 버린다
        self.pc = platform.node()
        self._login_screen()

    # ── 다른 스레드에서 일하기 ──
    def task(self, work, done=lambda r: None, say=None, failed=lambda: None):
        """work(conn)을 새 연결로 실행하고 결과를 화면 스레드의 done에 넘긴다."""
        self.working += 1
        session, screen = self.session, self.screen

        def body():
            conn = None
            try:
                conn = connect()
                if session:
                    session.verify(conn)
                self.q.put((done, work(conn), screen))
            except ship_auth.SessionEnded as e:
                self.q.put((None, str(e), screen))
            except SHOW_ERRORS as e:
                self.q.put(((say, failed), str(e), screen))
            except Exception as e:                      # 화면이 멈춘 채 남지 않게. 자세한 내용(값)은 보이지 않는다
                self.q.put(((say, failed), f"처리하지 못했습니다 ({type(e).__name__}).", screen))
            finally:
                if conn is not None:
                    conn.close()
                self.q.put(None)
        threading.Thread(target=body, daemon=True).start()
        if self.working == 1:
            self.root.after(50, self._poll)

    def _poll(self):
        while True:
            try:
                got = self.q.get_nowait()
            except queue.Empty:
                break
            if got is None:
                self.working -= 1
                continue
            target, value, screen = got
            if screen != self.screen:
                continue
            if target is None:
                self._session_ended(value)
            elif isinstance(target, tuple):
                say, failed = target
                failed()
                (say or self._say)(value, error=True)
            else:
                target(value)
        if self.working:
            self.root.after(50, self._poll)

    def _say(self, text, error=False):
        self.status.set(text)
        self.status_label.configure(foreground=COLORS[BLOCK] if error else COLORS[OK])

    def _session_ended(self, text):
        self.screen += 1
        self.session = self.control = None
        for child in self.root.winfo_children():
            child.destroy()
        self._login_screen()
        self._say(text, error=True)

    # ── 로그인 ──
    def _login_screen(self):
        self.login = ttk.Frame(self.root, padding=40)
        self.login.place(relx=0.5, rely=0.42, anchor="center")
        ttk.Label(self.login, text="송장 시스템", font=(FONT, 20, "bold")).pack(pady=(0, 6))
        ttk.Label(self.login, text="웹에서 쓰는 직원 코드를 입력하세요. 현장 PC는 현장 계정 코드를 씁니다.", font=(FONT, 10)).pack(pady=(0, 16))
        self.code = ttk.Entry(self.login, show="●", width=24, font=(FONT, 14), justify="center")
        self.code.pack()
        self.code.bind("<Return>", lambda e: self.do_login())
        self.login_btn = ttk.Button(self.login, text="들어가기", command=self.do_login)
        self.login_btn.pack(pady=12)
        self.status = tk.StringVar()
        self.status_label = ttk.Label(self.login, textvariable=self.status, font=(FONT, 10), wraplength=420)
        self.status_label.pack()
        self.code.focus_set()

    def do_login(self):
        code = self.code.get()
        self.code.delete(0, "end")
        self.login_btn.configure(state="disabled")

        def work(conn):
            with conn, conn.cursor() as cur:
                if len(ship_schema.existing(cur)) != len(ship_schema.TABLES):
                    raise StoreError("송장 시스템 표가 아직 만들어지지 않았습니다. 관리자에게 알려 주세요.")
            session = ship_auth.login(conn, code)
            with conn, conn.cursor() as cur:
                return session, session.is_leader(cur), store.reasons(cur)
        self.task(work, self.enter, failed=lambda: self.login_btn.configure(state="normal"))

    def enter(self, got):
        self.session, self.leader, self.reasons = got
        self.login.destroy()
        top = ttk.Frame(self.root, padding=(16, 8, 16, 0))
        top.pack(fill="x")
        ttk.Label(top, text=f"{self.session.name} · {self.pc}", font=(FONT, 10, "bold")).pack(side="right")
        self.status = tk.StringVar()
        self.status_label = ttk.Label(top, textvariable=self.status, font=(FONT, 10), wraplength=1000)
        self.status_label.pack(side="left")
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=8)
        frames = [ttk.Frame(self.tabs) for _ in range(4)]
        for frame, title in zip(frames, ("파일·검사", "출력", "재출력", "기록")):
            self.tabs.add(frame, text=title)
        self.files = App(self.root, host=frames[0], on_save=self.save_files)
        try:
            printers = ship_print.list_printers()
        except ship_print.PrintError as e:
            printers = []
            self._say(str(e), error=True)
        self._build_print(frames[1], printers)
        self._build_reprint(frames[2], printers)
        self._build_log(frames[3])
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)

    def _tab_changed(self, _event):
        n = self.tabs.index("current")
        if n == 1 and not self.control:
            self.refresh()
        elif n == 2:
            self.scan.focus_set()
        elif n == 3:
            self.refresh_log()

    # ── 파일 저장 ──
    def save_files(self, waybills: list[Waybill], dongs: dict[str, str], overwrite=()):
        self._say(f"송장 {len(waybills):,}건을 저장하는 중입니다…")

        def done(r: store.SaveResult):
            self._say(f"저장함: 새 송장 {r.new:,}건 · 그대로 {r.same:,}건 · 내용 바뀜 {r.updated:,}건")
            if r.conflicts and messagebox.askyesno(
                    "이미 뽑은 송장", f"이미 뽑은 송장 {len(r.conflicts):,}건의 내용이 새 파일과 다릅니다.\n\n"
                    + "\n".join(f"{no}: {r.changes[no]}"[:200] for no in r.conflicts[:8]) + ("\n…" if len(r.conflicts) > 8 else "")
                    + "\n\n새 내용으로 바꿀까요? 바꿔도 라벨은 재출력해야 새로 나옵니다.", parent=self.root, default="no"):
                self.save_files(waybills, dongs, r.conflicts)
        self.task(lambda conn: store.save(conn, waybills, dongs, self.session.name, overwrite), done)

    # ── 출력 화면 ──
    def _tree(self, parent, columns, height=8, mode="browse"):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height, selectmode=mode, style="Ship.Treeview")
        for name, width, stretch in columns:
            tree.heading(name, text=name)
            tree.column(name, width=width, minwidth=40, stretch=stretch)
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return frame, tree

    def _options(self, parent, printers):
        """프린터·용지·정렬 고르기. (프린터, 용지, 정렬) 변수를 돌려준다."""
        saved = load_papers()
        printer, paper, sort = tk.StringVar(), tk.StringVar(value=PAPERS[0]), tk.StringVar(value=SORTS[DEFAULT_SORT][0])
        for title, var, values in (("프린터", printer, printers), ("용지", paper, PAPERS), ("상품 정렬", sort, [v[0] for v in SORTS.values()])):
            ttk.Label(parent, text=title, font=(FONT, 10)).pack(anchor="w")
            box = ttk.Combobox(parent, textvariable=var, values=list(values), state="readonly", font=(FONT, 10))
            box.pack(fill="x", pady=(2, 8))
            if var is printer:
                box.bind("<<ComboboxSelected>>", lambda e: paper.set(saved.get(printer.get(), paper.get())))
        return printer, paper, sort

    def _build_print(self, tab, printers):
        right = ttk.Frame(tab, padding=12, width=330)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.p_printer, self.p_paper, self.p_sort = self._options(right, printers)
        self.include = tk.BooleanVar(value=False)
        ttk.Checkbutton(right, text="이지어드민 확인 전 송장도 뽑기\n(기록에 남습니다)", variable=self.include, command=self._count).pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(0, 8))
        ttk.Label(row, text="앞에서", font=(FONT, 10)).pack(side="left")
        self.limit = tk.StringVar()
        ttk.Entry(row, textvariable=self.limit, width=7, font=(FONT, 10), justify="right").pack(side="left", padx=6)
        ttk.Label(row, text="건만 (비우면 전부)", font=(FONT, 10)).pack(side="left")
        self.limit.trace_add("write", lambda *a: self._count())
        self.print_btn = ttk.Button(right, text="고른 묶음 출력", style="Ship.TButton", command=self.start_print)
        self.print_btn.pack(fill="x")
        row = ttk.Frame(right)
        row.pack(fill="x", pady=8)
        self.pause_btn = ttk.Button(row, text="일시정지", command=self.pause, state="disabled")
        self.pause_btn.pack(side="left", expand=True, fill="x")
        self.stop_btn = ttk.Button(row, text="중지", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(8, 0))
        self.bar = ttk.Progressbar(right, maximum=1)
        self.bar.pack(fill="x")
        self.p_text = tk.StringVar(value="왼쪽에서 묶음을 고르세요.")
        self.p_label = ttk.Label(right, textvariable=self.p_text, font=(FONT, 10), wraplength=300)
        self.p_label.pack(anchor="w", pady=8)

        left = ttk.Frame(tab, padding=12)
        left.pack(side="left", fill="both", expand=True)
        head = ttk.Frame(left)
        head.pack(fill="x", pady=(0, 6))
        ttk.Label(head, text=f"아직 안 뽑은 송장 (최근 {store.RECENT_DAYS}일)", font=(FONT, 12, "bold")).pack(side="left")
        ttk.Button(head, text="모두 고르기", command=lambda: self.groups.selection_set(self.groups.get_children())).pack(side="right")
        self.refresh_btn = ttk.Button(head, text="새로 고침", command=self.refresh)
        self.refresh_btn.pack(side="right", padx=8)
        self.cond = {k: tk.StringVar(value=ALL if k in CHOICES else "") for k in (*CHOICES, *TEXTS)}
        self.boxes, self.applied = {}, Filter()
        for names in (tuple(CHOICES), tuple(TEXTS)):
            bar = ttk.Frame(left)
            bar.pack(fill="x", pady=(0, 6))
            for n, name in enumerate(names):
                cell = ttk.Frame(bar)
                cell.grid(row=0, column=n, sticky="ew", padx=(0, 6))
                bar.columnconfigure(n, weight=1, uniform="cond")
                hint = f" ({TEXTS[name]})" if name in TEXTS else ""
                ttk.Label(cell, text=name + hint, font=(FONT, 8)).pack(anchor="w")
                if name in CHOICES:
                    w = self.boxes[name] = ttk.Combobox(cell, textvariable=self.cond[name], values=[ALL], state="readonly", width=8, font=(FONT, 9))
                    w.bind("<<ComboboxSelected>>", lambda e: self.apply_filter())
                else:
                    w = ttk.Entry(cell, textvariable=self.cond[name], width=8, font=(FONT, 9))
                    w.bind("<Return>", lambda e: self.apply_filter())
                w.pack(fill="x")
        ttk.Button(head, text="조건 지우기", command=self.clear_filter).pack(side="right")
        ttk.Button(head, text="조건 적용", command=self.apply_filter).pack(side="right", padx=8)
        frame, self.groups = self._tree(left, [("동", 70, False), ("판매처", 200, True), ("구분", 60, False), *((s, 120, False) for s in STATES)], 6, "extended")
        frame.pack(fill="both", expand=True)
        self.groups.bind("<<TreeviewSelect>>", lambda e: self._count())
        self.odd_title = tk.StringVar()
        ttk.Label(left, textvariable=self.odd_title, font=(FONT, 10, "bold")).pack(anchor="w", pady=(10, 4))
        frame, self.odd = self._tree(left, [("상태", 90, False), ("송장번호", 130, False), ("동", 60, False), ("판매처", 140, False), ("이유", 260, True)], 5)
        frame.pack(fill="both", expand=True)
        row = ttk.Frame(left)
        row.pack(fill="x", pady=(10, 4))
        ttk.Label(row, text="최근 묶음 — 용지가 걸렸으면 골라서 이어 뽑기", font=(FONT, 10, "bold")).pack(side="left")
        self.resume_btn = ttk.Button(row, text="이어 뽑기", command=self.start_resume)
        self.resume_btn.pack(side="right")
        self.last_no = ttk.Entry(row, width=8, font=(FONT, 10), justify="right")
        self.last_no.pack(side="right", padx=6)
        ttk.Label(row, text="마지막으로 제대로 나온 No.", font=(FONT, 10)).pack(side="right")
        frame, self.jobs = self._tree(left, [("묶음", 60, False), ("시작", 110, False), ("상태", 100, False), ("전체", 60, False), ("보냄", 60, False),
                                             ("불확실", 60, False), ("프린터", 160, True), ("용지", 70, False), ("사람", 80, False)], 5)
        frame.pack(fill="both", expand=True)
        self.rows, self.shown, self.wms, self.job_of, self.group_of = [], [], {}, {}, {}

    def refresh(self):
        self.refresh_btn.configure(state="disabled")

        def work(conn):
            with conn, conn.cursor() as cur:
                rows = store.sort_for_print(store.unprinted(cur))
                return rows, store.wms_states(cur, [s.waybill.tracking_no for s in rows]), store.recent_jobs(cur)
        self.task(work, self.show_groups, failed=lambda: self.refresh_btn.configure(state="normal"))

    @staticmethod
    def _key(s: store.Saved):
        return s.dong, s.waybill.brand, "합포" if s.waybill.is_combined else "단품"

    def show_groups(self, got):
        self.rows, self.wms, jobs = got
        self.refresh_btn.configure(state="disabled" if self.control else "normal")
        self.jobs.delete(*self.jobs.get_children())
        self.job_of = {self.jobs.insert("", "end", values=(j.id, f"{j.started_at.astimezone():%m-%d %H:%M}", JOB_STATES[j.status], f"{len(j.plan):,}",
                                                            f"{sent:,}", f"{unsure:,}", j.printer, j.paper, j.actor)): j for j, sent, unsure in jobs}
        for name, box in self.boxes.items():                   # 고른 값이 목록에서 사라져도 조건은 그대로 둔다(전체로 바뀌면 더 많이 나온다)
            box.configure(values=[ALL, *sorted({CHOICES[name](s) for s in self.rows}, key=natural_key)])
        self.apply_filter()

    def clear_filter(self):
        for name, var in self.cond.items():
            var.set(ALL if name in CHOICES else "")
        self.apply_filter()

    def apply_filter(self):
        """조건에 맞는 송장만 묶음으로 보인다. 잘못 적은 조건이면 아무것도 고를 수 없게 비운다."""
        error = ""
        try:
            self.applied = Filter.read({k: v.get() for k, v in self.cond.items()})
            self.shown = self.applied.pick(self.rows)
        except StoreError as e:
            self.applied, self.shown, error = None, [], str(e)
        for tree in (self.groups, self.odd):
            tree.delete(*tree.get_children())
        counts, self.group_of, odd = {}, {}, 0
        for s in self.shown:
            state, why = store.state_of(s, self.wms)
            counts.setdefault(self._key(s), dict.fromkeys(STATES, 0))[state] += 1
            if state in (CHECK, STOP):
                odd += 1
                if odd <= ODD_ROWS:
                    self.odd.insert("", "end", values=(state, s.waybill.tracking_no, s.dong, s.waybill.brand, why))
        self.odd_title.set(f"자동 출력에서 뺀 송장 {odd:,}건 — '확인 필요'는 확인한 뒤 재출력 화면에서 한 건씩 뽑습니다"
                           + (f" (앞 {ODD_ROWS}건만 표시)" if odd > ODD_ROWS else ""))
        for key, c in counts.items():
            iid = self.groups.insert("", "end", values=(key[0] or "미등록", *key[1:], *(f"{c[s]:,}" for s in STATES)))
            self.group_of[iid] = (key, c)
        self._count()
        if error and not self.control:
            self._print_say(error, error=True)

    def _limit(self) -> int | None:
        text = self.limit.get().strip()
        if not text:
            return None
        if not text.isdecimal() or not int(text):
            raise StoreError("'앞에서 n건만'에는 1 이상의 숫자를 넣어 주세요.")
        return int(text)

    def _count(self):
        picked = [self.group_of[i][1] for i in self.groups.selection() if i in self.group_of]
        n, w = sum(c[READY] for c in picked), sum(c[WAITING] for c in picked)
        n += w if self.include.get() else 0
        try:
            limit = self._limit()
        except StoreError as e:
            self._print_say(str(e), error=True)
            return
        if not self.control:
            self._print_say(f"뽑을 송장 {n:,}건" + (f" 중 앞에서 {limit:,}건" if limit and limit < n else "") + (f" · 확인 전 {w:,}건" + (" 포함" if self.include.get() else " 제외") if w else "")
                            if picked else "왼쪽에서 묶음을 고르세요.")

    def _print_say(self, text, error=False):
        self.p_text.set(text)
        self.p_label.configure(foreground=COLORS[BLOCK] if error else COLORS[OK])

    def _paper_ready(self, printer, paper, proceed, say):
        """지난번과 다른 용지면 한 장을 먼저 뽑아 확인한 뒤 진행한다."""
        if not printer:
            say("프린터를 고르세요.", error=True)
            return
        if load_papers().get(printer) == paper:
            proceed()
            return
        if not messagebox.askokcancel("용지 확인", f"'{printer}'에 {paper} 용지를 끼웠나요?\n확인을 누르면 시험용 한 장을 먼저 뽑습니다.", parent=self.root):
            return

        def work(_conn):
            dpi, send = open_sender(printer, paper)
            send([render_separator("시험", paper, "용지 확인용", dpi, FORMATS[paper])], "송장 용지 확인")

        def done(_):
            if messagebox.askyesno("용지 확인", "시험용 한 장이 잘리지 않고 잘 나왔나요?", parent=self.root):
                save_paper(printer, paper)
                proceed()
            else:
                say("출력하지 않았습니다. 용지와 프린터 설정을 확인하세요.", error=True)
        self.task(work, done, say)

    def _sort_key(self, var):
        return next(k for k, v in SORTS.items() if v[0] == var.get())

    def _set_printing(self, on: bool):
        self.control = Control() if on else None
        for b in (self.print_btn, self.resume_btn, self.refresh_btn):
            b.configure(state="disabled" if on else "normal")
        for b in (self.pause_btn, self.stop_btn):
            b.configure(state="normal" if on else "disabled")
        self.pause_btn.configure(text="일시정지")

    def _progress(self, done, total):
        self.q.put((lambda v: (self.bar.configure(maximum=max(1, v[1]), value=v[0]), self._print_say(f"프린터로 보내는 중: {v[0]:,} / {v[1]:,}")), (done, total), self.screen))

    def _run(self, work):
        """출력 스레드 시작. work(conn, control)이 (묶음 번호, 결과)를 돌려준다."""
        self._set_printing(True)
        control = self.control

        def done(got):
            job_id, r = got
            self._set_printing(False)
            text = f"묶음 {job_id}: 송장 {r.sent:,}건, 종이 {r.sheets:,}장을 프린터로 보냈습니다." + ("" if r.finished else " (중지함)")
            if r.skipped:
                text += f"\n보내지 않은 송장 {len(r.skipped):,}건:" + "".join(f"\n{no} {why}" for no, why in r.skipped[:5]) + ("\n…" if len(r.skipped) > 5 else "")
            self._print_say(text, error=bool(r.skipped))
            self.refresh()

        def failed():
            self._set_printing(False)
            self.refresh()
        self.task(lambda conn: work(conn, control), done, self._print_say, failed)

    def start_print(self):
        keys = {self.group_of[i][0] for i in self.groups.selection() if i in self.group_of}
        rows = [s for s in self.shown if self._key(s) in keys]
        try:
            limit, now = self._limit(), Filter.read({k: v.get() for k, v in self.cond.items()})
        except StoreError as e:
            self._print_say(str(e), error=True)
            return
        if now != self.applied:                                # 적어 놓고 적용하지 않은 조건으로 더 많이 뽑는 것을 막는다
            self.apply_filter()
            self._print_say("바뀐 조건을 적용했습니다. 묶음을 다시 고르고 건수를 확인하세요.", error=True)
            return
        if not rows:
            self._print_say("왼쪽에서 묶음을 고르세요.", error=True)
            return
        printer, paper, item_sort, session = self.p_printer.get(), self.p_paper.get(), self._sort_key(self.p_sort), self.session
        allow, actor = (READY, WAITING) if self.include.get() else (READY,), session.name

        count = sum(store.state_of(s, self.wms)[0] in allow for s in rows)
        count = min(count, limit or count)
        if not printer or not count:
            self._print_say("프린터를 고르세요." if not printer else "고른 묶음에 지금 뽑을 수 있는 송장이 없습니다.", error=True)
            return
        if not messagebox.askokcancel("출력 확인", f"송장 {count:,}건을 '{printer}'({paper})로 뽑습니다.\n조건: {now if now.values else '없음'}\n\n"
                                      "다른 곳(KSE 등)에서 이미 뽑은 송장이 아닌지 확인하세요.", parent=self.root):
            return

        def proceed():
            def work(conn, control):
                dpi, send = open_sender(printer, paper)
                state = store.current_states(conn, [s.waybill.tracking_no for s in rows])      # 화면을 띄운 뒤 바뀐 것을 뺀다
                plan = [s.waybill.tracking_no for s in rows if state[s.waybill.tracking_no][0] in allow][:limit]
                if not plan:
                    raise StoreError("고른 묶음에 지금 뽑을 수 있는 송장이 없습니다.")
                with conn, conn.cursor() as cur:
                    job_id = store.create_job(cur, plan, printer, paper, item_sort, self.pc, actor)
                return job_id, run_job(conn, job_id, actor, dpi, send, control, self._progress, allow=allow, check=session.verify)
            self._run(work)
        self._paper_ready(printer, paper, proceed, self._print_say)

    def start_resume(self):
        picked = self.jobs.selection()
        job = self.job_of.get(picked[0]) if picked else None
        text = self.last_no.get().strip()
        if not job or not text.isdigit() or int(text) > len(job.plan):
            self._print_say("아래에서 묶음을 고르고, 마지막으로 제대로 나온 No.를 넣으세요. 하나도 안 나왔으면 0입니다.", error=True)
            return
        after, session = int(text), self.session
        if after == len(job.plan):
            self._print_say("이 묶음의 마지막 번호입니다. 더 뽑을 것이 없습니다.")
            return
        if not messagebox.askokcancel("이어 뽑기", f"묶음 {job.id}의 No.{after + 1}부터 {len(job.plan)}까지 {len(job.plan) - after:,}건을\n'{job.printer}'({job.paper})로 뽑습니다.\n"
                                      f"No.{after + 1} 뒤로 이미 나온 라벨이 있으면 버려 주세요.", parent=self.root):
            return

        def work(conn, control):
            dpi, send = open_sender(job.printer, job.paper)
            return job.id, run_job(conn, job.id, session.name, dpi, send, control, self._progress, after=after, check=session.verify)
        self._run(work)

    def pause(self):
        if self.control.go.is_set():
            self.control.go.clear()
            self.pause_btn.configure(text="계속")
            self._print_say("지금 보내는 200장까지만 보내고 기다립니다.")
        else:
            self.control.go.set()
            self.pause_btn.configure(text="일시정지")

    def stop(self):
        self.control.stop()
        self._print_say("지금 보내는 200장까지만 보내고 멈춥니다.")

    # ── 재출력 화면 ──
    def _build_reprint(self, tab, printers):
        right = ttk.Frame(tab, padding=12, width=330)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.r_printer, self.r_paper, self.r_sort = self._options(right, printers)
        ttk.Label(right, text="재출력 사유 (꼭 골라야 합니다)", font=(FONT, 10, "bold")).pack(anchor="w", pady=(4, 2))
        self.reason = tk.StringVar()
        self.reason_btns = []
        for name, counted in self.reasons:
            b = ttk.Radiobutton(right, text=name + ("" if counted else "  (횟수에 안 셈)"), value=name, variable=self.reason, state="disabled")
            b.pack(anchor="w")
            self.reason_btns.append(b)
        self.one_btn = ttk.Button(right, text="출력", style="Ship.TButton", command=self.start_one, state="disabled")
        self.one_btn.pack(fill="x", pady=(10, 0))
        self.exclude_btn = ttk.Button(right, text="기록 제외", command=self.toggle_exclude, state="disabled")
        if self.leader:
            self.exclude_btn.pack(fill="x", pady=(24, 0))

        left = ttk.Frame(tab, padding=12)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="송장번호를 스캔하세요", font=(FONT, 12, "bold")).pack(anchor="w")
        self.scan = ttk.Entry(left, font=(FONT, 16), width=22)
        self.scan.pack(anchor="w", pady=8)
        self.scan.bind("<Return>", lambda e: self.look_up())
        self.one_text = tk.StringVar()
        self.one_label = ttk.Label(left, textvariable=self.one_text, font=(FONT, 11), wraplength=760, justify="left")
        self.one_label.pack(anchor="w", pady=(0, 8))
        frame, self.one_items = self._tree(left, [("로케이션", 130, False), ("상품명", 380, True), ("수량", 60, False)], 9)
        frame.pack(fill="both", expand=True)
        ttk.Label(left, text="지난 출력", font=(FONT, 10, "bold")).pack(anchor="w", pady=(10, 4))
        frame, self.one_history = self._tree(left, [("시각", 130, False), ("종류", 80, False), ("사유", 160, True), ("횟수", 60, False), ("상태", 80, False), ("사람", 90, False), ("PC", 110, False)], 6)
        frame.pack(fill="both", expand=True)
        self.one, self.asked = None, 0

    def _one_say(self, text, error=False):
        self.one_text.set(text)
        self.one_label.configure(foreground=COLORS[BLOCK] if error else COLORS[OK])

    def _clear_one(self):
        self.one = None
        self.reason.set("")
        for b in (*self.reason_btns, self.one_btn, self.exclude_btn):
            b.configure(state="disabled")
        for tree in (self.one_items, self.one_history):
            tree.delete(*tree.get_children())

    def look_up(self, tracking=None):
        no = tracking or clean_scan(self.scan.get())
        self.scan.delete(0, "end")
        self._clear_one()
        if not no:
            return
        self.asked += 1                                        # 연달아 스캔하면 마지막 것만 화면에 보인다
        mine = self.asked

        def work(conn):
            with conn, conn.cursor() as cur:
                saved = store.load_saved(cur, [no]).get(no)
                if not saved:
                    raise StoreError(f"{no}: 저장된 송장이 아닙니다. 파일을 먼저 저장하거나 번호를 확인하세요.")
                saved.superseded = bool(store.superseded(cur, [no]))
                return saved, store.state_of(saved, store.wms_states(cur, [no])), store.history(cur, no)
        self.task(work, lambda got: self.show_one(got) if mine == self.asked else None,
                  lambda *a, **k: self._one_say(*a, **k) if mine == self.asked else None)

    def show_one(self, got):
        self._clear_one()
        self.one = s, (state, why), logs = got
        w, counted = s.waybill, sum(h.counted for h in logs)
        for i in store.label_items(s, self._sort_key(self.r_sort)):
            self.one_items.insert("", "end", values=(i.location, i.name, i.qty))
        for h in logs:
            self.one_history.insert("", "end", values=(f"{h.at.astimezone():%Y-%m-%d %H:%M}", KINDS[h.kind], h.reason or "", "셈" if h.counted else "",
                                                       "보냄" if h.status == "sent" else "불확실", h.actor, h.pc))
        text = f"{w.tracking_no}   {s.dong or '동 미등록'} · {w.brand} · {'합포' if w.is_combined else '단품'} · 주문 {', '.join(w.orders[:3])}\n"
        text += f"재출력 {counted}회" if logs else "아직 뽑지 않은 송장입니다. 사유 없이 처음 출력합니다."
        text += "" if state == READY else f"\n{state}: {why}"
        self._one_say(text, error=state in (CHECK, STOP))
        for b in self.reason_btns if logs else ():
            b.configure(state="normal")
        self.exclude_btn.configure(state="normal", text="제외 되돌리기" if s.excluded else "기록 제외")
        if not s.excluded and (logs or state != STOP):           # 막힌 송장의 처음 출력은 여기서도 안 된다
            self.one_btn.configure(state="normal", text="재출력" if logs else "처음 출력")

    def start_one(self):
        s, (state, why), logs = self.one
        no, reason, actor = s.waybill.tracking_no, self.reason.get() or None, self.session.name
        if logs and not reason:
            messagebox.showwarning("재출력 사유", "재출력 사유를 골라 주세요.", parent=self.root)
            return
        if state in (CHECK, STOP) and not messagebox.askyesno("확인", f"{state}: {why}\n\n그래도 뽑을까요?", parent=self.root, default="no"):
            return
        printer, paper, item_sort = self.r_printer.get(), self.r_paper.get(), self._sort_key(self.r_sort)

        def proceed():
            self.one_btn.configure(state="disabled")

            def work(conn):
                dpi, send = open_sender(printer, paper)
                if store.current_states(conn, [no])[no] != (state, why):
                    raise StoreError(f"{no}: 조회한 뒤 상태가 바뀌었습니다. 다시 스캔해 주세요.")
                return print_one(conn, no, reason, printer, paper, item_sort, self.pc, actor, dpi, send, unconfirmed=state != READY)

            def done(sheets):
                self._say(f"{no}: {sheets}장을 프린터로 보냈습니다.")
                if self.one and self.one[0] is s:             # 그사이 다른 송장을 스캔했으면 그대로 둔다
                    self.look_up(no)
                self.scan.focus_set()
            self.task(work, done, self._one_say)
        self._paper_ready(printer, paper, proceed, self._one_say)

    def toggle_exclude(self):
        s = self.one[0]
        no, now = s.waybill.tracking_no, not s.excluded
        if not messagebox.askyesno("기록 제외", f"{no}을(를) " + ("출력 대상에서 제외할까요? 기록은 지워지지 않습니다." if now else "다시 출력할 수 있게 되돌릴까요?"), parent=self.root):
            return
        self.task(lambda conn: store.set_excluded(conn, no, now, self.session.name, "", self.session.is_leader), lambda _: self.look_up(no), self._one_say)

    # ── 기록 화면 ──
    def _build_log(self, tab):
        box = ttk.Frame(tab, padding=12)
        box.pack(fill="both", expand=True)
        self.log_text = tk.StringVar()
        ttk.Label(box, textvariable=self.log_text, font=(FONT, 11, "bold"), wraplength=1200).pack(anchor="w", pady=(0, 8))
        frame, self.log = self._tree(box, [("시각", 140, False), ("송장번호", 140, False), ("동", 60, False), ("판매처", 160, True), ("사유", 180, True),
                                           ("횟수", 60, False), ("사람", 100, False), ("PC", 120, False)], 20)
        frame.pack(fill="both", expand=True)

    def refresh_log(self):
        def work(conn):
            with conn, conn.cursor() as cur:
                return store.reprints(cur)

        def show(rows):
            self.log.delete(*self.log.get_children())
            by: dict[str, int] = {}
            for at, *rest, reason, counted, actor, pc in rows:
                by[reason] = by.get(reason, 0) + 1
                self.log.insert("", "end", values=(f"{at.astimezone():%Y-%m-%d %H:%M}", *rest, reason, "셈" if counted else "", actor, pc))
            self.log_text.set(f"최근 {store.LOG_DAYS}일 재출력 {len(rows):,}건" + "".join(f"  ·  {k} {v:,}" for k, v in sorted(by.items(), key=lambda x: -x[1])))
        self.task(work, show)

    # ── 닫기 ──
    def close(self):
        if self.control:
            messagebox.showwarning("출력 중", "출력 중에는 닫을 수 없습니다. 먼저 중지를 눌러 주세요.", parent=self.root)
            return
        if self.session:
            session, self.session = self.session, None
            self.root.withdraw()
            self.task(lambda conn: ship_auth.logout(conn, session), lambda _: self.root.destroy(), lambda *a, **k: None, self.root.destroy)
        else:
            self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Main(window)
    window.mainloop()
