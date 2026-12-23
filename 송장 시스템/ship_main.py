"""송장 시스템 — 로그인·파일·출력·재출력·박스·기록 화면 (AX-20261029-01 3-1단계, 서버 PC 전용).

실행: py -3 ship_main.py
DB 작업과 출력은 화면과 다른 스레드에서 하고, 스레드마다 연결을 새로 연다. 판단은 ship_store·ship_job이 한다.
"""
from __future__ import annotations

import json
import platform
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import ship_auth
import ship_box
import ship_print
import ship_schema
import ship_store as store
from ship_app import COLORS, FONT, OK, WARN, App, BLOCK
from ship_box_ui import BoxPage
from ship_db import DbError, connect
from ship_files import BATCHES, Waybill
from ship_filter import ALL, CHOICES, TEXTS, Filter
from ship_items import DEFAULT_SORT, SORTS, natural_key
from ship_job import PAPERS, Control, print_many, print_one, run_job
from ship_render import FORMATS, mm_px, render_separator
from ship_store import CHECK, READY, STOP, WAITING, StoreError

PAPER_FILE = Path(__file__).resolve().parent / "ship_printers.json"        # PC마다 따로, 커밋하지 않음
STATES = (READY, WAITING, CHECK, STOP)
KINDS = {"first": "처음", "resume": "이어 뽑기", "reprint": "재출력"}
JOB_STATES = {"running": "진행 중/끊김", "stopped": "멈춤", "done": "끝"}
MAIN_CONDITIONS = ("동", "판매처", "구분")       # 늘 보이는 조건. 나머지는 '조건 더 보기'
LIST_MAX = 500                  # 한꺼번에 재출력할 수 있는 최대 건수
ODD_ROWS = 500                  # 막힌 송장 목록에 그릴 최대 줄 수 (수만 줄이면 화면이 멈춘다)
# 웹앱과 같은 색 (남색 메뉴, 주요 동작 파랑)
NAVY, NAVY_ON, BLUE, BLUE_ON, GRAY, SOFT = "#14213D", "#2563EB", "#2563EB", "#1D4ED8", "#A9B1BD", "#C9D3E6"
PAGES = (                       # 메뉴 이름, 한 줄 설명. 순서가 화면 번호다
    ("파일 넣기", "KSE 주문 파일과 이지어드민 원본을 넣고 검사한 뒤 저장합니다."),
    ("출력", "동과 판매처별로 골라 처음 출력합니다."),
    ("이어 뽑기", "용지 걸림이나 끊김으로 멈춘 묶음을 이어서 뽑습니다."),
    ("재출력", "이미 뽑은 송장을 다시 뽑습니다. 여러 건을 한꺼번에 할 수 있습니다."),
    ("확인할 송장", "취소·보류·배송 처리로 자동 출력에서 빠진 송장과 이유입니다."),
    ("재출력 기록", "누가 언제 왜 다시 뽑았는지 봅니다."),
    ("박스", "라벨에 찍히는 박스를 정하고 고칩니다."),
)
MENU = (("매일 하는 일", (0, 1, 3)), ("문제가 생겼을 때", (2, 4)), ("관리", (6, 5)))
ORDER_ROWS = 300
SHOW_ERRORS = (StoreError, DbError, ship_print.PrintError, ship_auth.LoginError)


ORDER_FILE = PAPER_FILE.with_name("ship_order.json")                         # 마지막에 쓴 순서. PC마다 따로
NONE = "없음"


def load_order() -> dict[str, list[str]]:
    """{"order": 송장 순서, "items": 라벨 안 상품 순서}. 모르는 값이 있으면 기본 순서로."""
    found = {"order": list(store.DEFAULT_ORDER), "items": [DEFAULT_SORT]}
    try:
        data = json.loads(ORDER_FILE.read_text(encoding="utf-8"))
        for name, known, most in (("order", store.ORDERS, 3), ("items", SORTS, 2)):
            if 0 < len(data[name]) <= most and all(k in known for k in data[name]):
                found[name] = list(data[name])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return found


def save_order(order: list[str], items: list[str]) -> None:
    try:
        ORDER_FILE.write_text(json.dumps({"order": order, "items": items}), encoding="utf-8")
    except OSError:
        pass                                                  # 다음에 다시 고르면 된다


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


class Primary(tk.Button):
    """화면마다 하나뿐인 주요 동작 단추. 누를 수 없을 때는 회색."""

    def __init__(self, parent, text, command, **kw):
        super().__init__(parent, text=text, command=command, font=(FONT, 14, "bold"), fg="white", disabledforeground="white", activeforeground="white",
                         activebackground=BLUE_ON, relief="flat", bd=0, pady=10, cursor="hand2")
        self.configure(state=kw.get("state", "normal"))

    def configure(self, **kw):
        if "state" in kw:
            kw["bg"] = BLUE if kw["state"] == "normal" else GRAY
        return super().configure(**kw)


class Main:
    def __init__(self, root):
        self.root = root
        root.title("송장 시스템")
        root.geometry("1320x860")
        root.minsize(1240, 720)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.session = None
        self.q: queue.Queue = queue.Queue()
        self.working = 0
        self.control: Control | None = None            # 출력 중일 때만 있다
        self.screen = 0                                # 로그인이 끝나면 올라간다. 옛 화면 앞으로 온 결과는 버린다
        self.pc = platform.node()
        self.box = ship_box.Boxes()
        self._login_screen()

    # ── 연습 모드(ship_practice)가 바꿔 끼우는 곳 ──
    def _connect(self):
        return connect()

    def _sender(self, printer, paper):
        return open_sender(printer, paper)

    def _save(self, conn, waybills, dongs, overwrite):
        return store.save(conn, waybills, dongs, self.session.name, overwrite)

    def _logout(self, conn, session):
        ship_auth.logout(conn, session)

    # ── 다른 스레드에서 일하기 ──
    def task(self, work, done=lambda r: None, say=None, failed=lambda: None):
        """work(conn)을 새 연결로 실행하고 결과를 화면 스레드의 done에 넘긴다."""
        self.working += 1
        session, screen = self.session, self.screen

        def body():
            conn = None
            try:
                conn = self._connect()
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
        style = ttk.Style(self.root)
        style.layout("Hidden.TNotebook.Tab", [])                # 탭 대신 왼쪽 메뉴로 옮겨 다닌다
        style.configure("Hidden.TNotebook", borderwidth=0)
        style.configure("Big.Treeview", font=(FONT, 12), rowheight=34)
        style.configure("Big.Treeview.Heading", font=(FONT, 11, "bold"))
        style.configure("Ship.TRadiobutton", font=(FONT, 11))
        style.configure("Ship.TCheckbutton", font=(FONT, 11))
        self._build_menu()
        self._build_running()
        top = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        top.pack(fill="x")
        ttk.Label(top, text="찾기", font=(FONT, 12, "bold")).pack(side="left")
        self.find = ttk.Entry(top, font=(FONT, 14), width=22)
        self.find.pack(side="left", padx=8)
        self.find.bind("<Return>", lambda e: self.search_top())
        ttk.Label(top, text="송장·주문·장바구니 번호", font=(FONT, 10), foreground="#5B6472").pack(side="left")
        self.status = tk.StringVar()
        self.status_label = ttk.Label(top, textvariable=self.status, font=(FONT, 12, "bold"), wraplength=560, justify="right")
        self.status_label.pack(side="right")
        self.tabs = ttk.Notebook(self.root, style="Hidden.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        frames = []
        for title, guide in PAGES:
            page = ttk.Frame(self.tabs)
            self.tabs.add(page, text=title)
            head = ttk.Frame(page, padding=(16, 4, 16, 0))
            head.pack(fill="x")
            ttk.Label(head, text=title, font=(FONT, 18, "bold")).pack(side="left")
            ttk.Label(head, text=guide, font=(FONT, 11), foreground="#5B6472").pack(side="left", padx=12, pady=(6, 0))
            frames.append(ttk.Frame(page))
            frames[-1].pack(fill="both", expand=True)
        self.files = App(self.root, host=frames[0], on_save=self.save_files)
        self.files.box_of = lambda w: self.box.label(w.items)
        try:
            printers = ship_print.list_printers()
        except ship_print.PrintError as e:
            printers = []
            self._say(str(e), error=True)
        self._build_print(frames[1], printers)
        self._build_jobs(frames[2])
        self._build_reprint(frames[3], printers)
        self._build_odd(frames[4])
        self._build_log(frames[5])
        self.box_page = BoxPage(self, frames[6], Primary)
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self._show_menu()
        self.refresh()

    # ── 왼쪽 메뉴 ──
    def _build_menu(self):
        side = tk.Frame(self.root, bg=NAVY, width=210)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Label(side, text="송장 시스템", bg=NAVY, fg="white", font=(FONT, 16, "bold")).pack(anchor="w", padx=16, pady=(18, 6))
        self.menu, self.badges = {}, {}
        for section, pages in MENU:
            tk.Label(side, text=section, bg=NAVY, fg=SOFT, font=(FONT, 10)).pack(anchor="w", padx=16, pady=(16, 4))
            for n in pages:
                row = tk.Frame(side, bg=NAVY, cursor="hand2")
                row.pack(fill="x", padx=8, pady=1)
                name = tk.Label(row, text=PAGES[n][0], bg=NAVY, fg="white", font=(FONT, 13), pady=8, padx=10, anchor="w")
                name.pack(side="left", fill="x", expand=True)
                badge = tk.Label(row, bg=NAVY, fg="white", font=(FONT, 11, "bold"), padx=10)
                badge.pack(side="right", fill="y")
                for w in (row, name, badge):
                    w.bind("<Button-1>", lambda e, n=n: self.tabs.select(n))
                self.menu[n], self.badges[n] = (row, name, badge), badge
        tk.Label(side, text=f"{self.session.name}\n{self.pc}", bg=NAVY, fg=SOFT, font=(FONT, 10), justify="left").pack(side="bottom", anchor="w", padx=16, pady=14)

    def _show_menu(self):
        now = self.tabs.index("current")
        for n, widgets in self.menu.items():
            for w in widgets:
                w.configure(bg=NAVY_ON if n == now else NAVY)

    def _badge(self, n, count):
        self.badges[n].configure(text=f"{count:,}" if count else "")

    def search_top(self):
        text = self.find.get()
        self.find.delete(0, "end")
        if text.strip():
            self.tabs.select(3)
            self.look_up(clean_scan(text))

    def _tab_changed(self, _event):
        self._show_menu()
        n = self.tabs.index("current")
        if n in (1, 2, 4, 6) and not self.control:
            self.refresh()
        elif n == 3:
            self.scan.focus_set()
        elif n == 5:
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
                return
            self.tabs.select(1)
        self.task(lambda conn: self._save(conn, waybills, dongs, overwrite), done)

    # ── 출력 화면 ──
    def _tree(self, parent, columns, height=8, mode="browse", style="Ship.Treeview"):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height, selectmode=mode, style=style)
        for name, width, stretch in columns:
            tree.heading(name, text=name)
            tree.column(name, width=width, minwidth=40, stretch=stretch)
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return frame, tree

    def _options(self, parent, printers):
        """프린터·용지 고르기. (프린터, 용지) 변수를 돌려준다."""
        saved = load_papers()
        first = next((p for p in printers if p in saved), "")      # 이 PC에서 용지를 확인한 적 있는 프린터를 미리 골라 둔다
        printer, paper = tk.StringVar(value=first), tk.StringVar(value=saved.get(first, PAPERS[0]))
        for title, var, values in (("프린터", printer, printers), ("용지", paper, PAPERS)):
            row = ttk.Frame(parent)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=title, font=(FONT, 11), width=8).pack(side="left")
            box = ttk.Combobox(row, textvariable=var, values=list(values), state="readonly", font=(FONT, 11))
            box.pack(side="left", fill="x", expand=True)
            if var is printer:
                box.bind("<<ComboboxSelected>>", lambda e: paper.set(saved.get(printer.get(), paper.get())))
        return printer, paper

    def _item_ranks(self, parent, title=""):
        """라벨 한 장 안의 상품 순서 고르기 (1순위, 2순위)."""
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)
        if title:
            ttk.Label(row, text=title, font=(FONT, 11), width=8).pack(side="left")
        return self._ranks(row, SORTS, load_order()["items"], 2, "left")

    def _ranks(self, parent, choices, now, count, side):
        """1순위부터 고르는 칸들. 1순위 말고는 '없음'을 고를 수 있다."""
        names, out = [v[0] for v in choices.values()], []
        for n in range(count):
            row = parent
            if side == "top":
                row = ttk.Frame(parent)
                row.pack(fill="x", pady=3)
                ttk.Label(row, text=f"{n + 1}순위", font=(FONT, 11), width=8).pack(side="left")
            var = tk.StringVar(value=choices[now[n]][0] if n < len(now) else NONE)
            ttk.Combobox(row, textvariable=var, values=names if n == 0 else [NONE, *names], state="readonly", font=(FONT, 11), width=8, height=12).pack(
                side="left", fill="x", expand=True, padx=(0, 4 if side == "left" and n + 1 < count else 0))
            out.append(var)
        return out

    def _build_running(self):
        """출력 진행 표시. 어느 화면에 있든 아래에 보인다."""
        bar = ttk.Frame(self.root, padding=(16, 0, 16, 10))
        bar.pack(side="bottom", fill="x")
        self.stop_btn = ttk.Button(bar, text="중지", command=self.stop, state="disabled", style="Ship.TButton")
        self.stop_btn.pack(side="right")
        self.pause_btn = ttk.Button(bar, text="일시정지", command=self.pause, state="disabled", style="Ship.TButton")
        self.pause_btn.pack(side="right", padx=8)
        self.run_text = tk.StringVar(value="출력 대기")
        ttk.Label(bar, textvariable=self.run_text, font=(FONT, 11), width=26).pack(side="left")
        self.bar = ttk.Progressbar(bar, maximum=1)
        self.bar.pack(side="left", fill="x", expand=True, padx=8)

    def _build_print(self, tab, printers):
        right = ttk.Frame(tab, padding=16, width=380)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        ttk.Label(right, text="② 프린터와 용지", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 6))
        self.p_printer, self.p_paper = self._options(right, printers)
        ttk.Label(right, text="③ 송장 나오는 순서", font=(FONT, 13, "bold")).pack(anchor="w", pady=(14, 4))
        self.p_order = self._ranks(right, store.ORDERS, load_order()["order"], 3, "top")
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text="동·판매처별로 나눈 뒤 적용", font=(FONT, 10)).pack(side="left")
        ttk.Button(row, text="순서 미리 보기", command=self.preview_order).pack(side="right")
        ttk.Label(right, text="라벨 한 장 안의 상품 순서", font=(FONT, 11)).pack(anchor="w", pady=(8, 0))
        self.p_sort = self._item_ranks(right)
        ttk.Label(right, text="④ 출력", font=(FONT, 13, "bold")).pack(anchor="w", pady=(14, 4))
        row = ttk.Frame(right)
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="앞에서", font=(FONT, 11)).pack(side="left")
        self.limit = tk.StringVar()
        ttk.Entry(row, textvariable=self.limit, width=7, font=(FONT, 12), justify="right").pack(side="left", padx=6)
        ttk.Label(row, text="건만 (비우면 전부)", font=(FONT, 11)).pack(side="left")
        self.limit.trace_add("write", lambda *a: self._count())
        self.include = tk.BooleanVar(value=False)
        ttk.Checkbutton(right, text="이지어드민 확인 전 송장도 뽑기", variable=self.include, command=self._count, style="Ship.TCheckbutton").pack(anchor="w", pady=(0, 8))
        self.p_text = tk.StringVar()
        self.p_label = ttk.Label(right, textvariable=self.p_text, font=(FONT, 13, "bold"), wraplength=340)
        self.p_label.pack(anchor="w", pady=(0, 8))
        self.print_btn = Primary(right, "출력하기", self.start_print)
        self.print_btn.pack(fill="x")

        left = ttk.Frame(tab, padding=16)
        left.pack(side="left", fill="both", expand=True)
        head = ttk.Frame(left)
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text="① 뽑을 묶음을 누르세요 (여러 개 가능)", font=(FONT, 13, "bold")).pack(side="left")
        ttk.Button(head, text="모두 고르기", style="Ship.TButton", command=lambda: self.groups.selection_set(self.groups.get_children())).pack(side="right")
        self.refresh_btn = ttk.Button(head, text="새로 고침", style="Ship.TButton", command=self.refresh)
        self.refresh_btn.pack(side="right", padx=8)
        self.cond = {k: tk.StringVar(value=ALL if k in CHOICES else "") for k in (*CHOICES, *TEXTS)}
        self.boxes, self.applied = {}, Filter()
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(0, 8))
        for name in MAIN_CONDITIONS:
            ttk.Label(bar, text=name, font=(FONT, 11)).pack(side="left", padx=(0, 4))
            self._condition(bar, name, 6 if name != "판매처" else 15).pack(side="left", padx=(0, 10))
        self.more_btn = ttk.Button(bar, text="조건 더 보기 ▾", command=self.toggle_more)
        self.more_btn.pack(side="left")
        ttk.Button(bar, text="조건 지우기", command=self.clear_filter).pack(side="left", padx=8)
        self.more = ttk.Frame(left)
        names = [n for n in (*CHOICES, *TEXTS) if n not in MAIN_CONDITIONS]
        for n, name in enumerate(names):
            cell = ttk.Frame(self.more)
            cell.grid(row=n // 3, column=n % 3, sticky="ew", padx=(0, 12), pady=(0, 6))
            self.more.columnconfigure(n % 3, weight=1, uniform="cond")
            ttk.Label(cell, text=name + (f" ({TEXTS[name]})" if name in TEXTS else ""), font=(FONT, 10)).pack(anchor="w")
            self._condition(cell, name, 10).pack(fill="x")
        ttk.Button(self.more, text="조건 적용", style="Ship.TButton", command=self.apply_filter).grid(row=len(names) // 3, column=len(names) % 3, sticky="ew")
        self.cond_text = tk.StringVar()
        ttk.Label(left, textvariable=self.cond_text, font=(FONT, 11), foreground=COLORS[WARN]).pack(side="bottom", anchor="w", pady=(8, 0))
        naming = ttk.Frame(left)
        naming.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Label(naming, text="고른 묶음에 이름 붙이기", font=(FONT, 11)).pack(side="left", padx=(0, 8))
        for name in (*BATCHES, ""):
            ttk.Button(naming, text=name or "지우기", width=6, command=lambda name=name: self.name_batch(name)).pack(side="left", padx=(0, 4))
        self.group_box, self.groups = self._tree(left, [("선택", 44, False), ("동", 48, False), ("판매처", 110, True), ("등록 시간", 108, False), ("묶음", 50, False), ("구분", 50, False), ("출력 가능", 76, False),
                                                        ("확인 전", 62, False), ("빠짐", 46, False)], 8, "extended", "Big.Treeview")
        self.group_box.pack(fill="both", expand=True)
        self.groups.bind("<<TreeviewSelect>>", lambda e: self._count())
        self.groups.bind("<Button-1>", self._toggle_group)
        self.rows, self.shown, self.wms, self.job_of, self.group_of = [], [], {}, {}, {}

    def _condition(self, parent, name, width):
        if name in CHOICES:
            w = self.boxes[name] = ttk.Combobox(parent, textvariable=self.cond[name], values=[ALL], state="readonly", width=width, font=(FONT, 11))
            w.bind("<<ComboboxSelected>>", lambda e: self.apply_filter())
        else:
            w = ttk.Entry(parent, textvariable=self.cond[name], width=width, font=(FONT, 11))
            w.bind("<Return>", lambda e: self.apply_filter())
        return w

    def toggle_more(self):
        if self.more.winfo_manager():
            self.more.pack_forget()
            self.more_btn.configure(text="조건 더 보기 ▾")
        else:
            self.more.pack(fill="x", pady=(0, 8), before=self.group_box)
            self.more_btn.configure(text="조건 접기 ▴")

    def _toggle_group(self, event):
        """누를 때마다 고르거나 푼다. Ctrl 키를 몰라도 여러 개를 고를 수 있다."""
        row = self.groups.identify_row(event.y)
        if row:
            self.groups.selection_toggle(row)
            return "break"

    def _build_odd(self, tab):
        box = ttk.Frame(tab, padding=16)
        box.pack(fill="both", expand=True)
        self.odd_title = tk.StringVar()
        ttk.Label(box, textvariable=self.odd_title, font=(FONT, 13, "bold")).pack(anchor="w")
        ttk.Label(box, text="'확인 필요'는 줄을 두 번 누르면 재출력 화면에서 한 건씩 뽑을 수 있습니다. '출력 막음'은 처음 출력을 할 수 없습니다.", font=(FONT, 11)).pack(anchor="w", pady=(4, 8))
        frame, self.odd = self._tree(box, [("상태", 110, False), ("송장번호", 170, False), ("동", 80, False), ("판매처", 200, False), ("이유", 300, True)], 14, style="Big.Treeview")
        frame.pack(fill="both", expand=True)
        self.odd.bind("<Double-1>", self._open_odd)

    def _open_odd(self, _event):
        picked = self.odd.selection()
        if picked:
            self.tabs.select(3)
            self.look_up(self.odd.set(picked[0], "송장번호"))

    def _build_jobs(self, tab):
        box = ttk.Frame(tab, padding=16)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text="① 문제가 생긴 묶음을 누르세요", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 8))
        frame, self.jobs = self._tree(box, [("묶음", 70, False), ("시작", 130, False), ("상태", 120, False), ("전체", 80, False), ("보냄", 80, False),
                                            ("불확실", 80, False), ("프린터", 200, True), ("용지", 90, False), ("사람", 110, False)], 9, style="Big.Treeview")
        frame.pack(fill="both", expand=True)
        ttk.Label(box, text="② 어떻게 할까요?  (No.는 라벨 오른쪽 아래 '출력 No.'입니다)", font=(FONT, 13, "bold")).pack(anchor="w", pady=(16, 8))
        row = ttk.Frame(box)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="용지 걸림·끊김:  마지막으로 잘 나온 No.", font=(FONT, 12)).pack(side="left")
        self.last_no = ttk.Entry(row, width=7, font=(FONT, 13), justify="right")
        self.last_no.pack(side="left", padx=8)
        ttk.Label(row, text="다음부터 끝까지", font=(FONT, 12)).pack(side="left")
        self.resume_btn = ttk.Button(row, text="이어 뽑기", style="Ship.TButton", command=self.start_resume)
        self.resume_btn.pack(side="left", padx=12)
        row = ttk.Frame(box)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="흐림·오염:  No.", font=(FONT, 12)).pack(side="left")
        self.from_no, self.to_no = (ttk.Entry(row, width=7, font=(FONT, 13), justify="right") for _ in range(2))
        self.from_no.pack(side="left", padx=8)
        ttk.Label(row, text="부터", font=(FONT, 12)).pack(side="left")
        self.to_no.pack(side="left", padx=8)
        ttk.Label(row, text="까지만", font=(FONT, 12)).pack(side="left")
        ttk.Button(row, text="재출력 목록에 담기", style="Ship.TButton", command=self.pick_range).pack(side="left", padx=12)

    def _picked_job(self):
        picked = self.jobs.selection()
        return self.job_of.get(picked[0]) if picked else None

    def pick_range(self):
        job, a, b = self._picked_job(), self.from_no.get().strip(), self.to_no.get().strip()
        if not job or not (a.isdecimal() and b.isdecimal()) or not 1 <= int(a) <= int(b) <= len(job.plan):
            self._say("묶음을 고르고, 다시 뽑을 No.의 시작과 끝을 넣으세요.", error=True)
            return
        self.tabs.select(3)
        self.add_many(job.plan[int(a) - 1:int(b)])

    def refresh(self):
        self.refresh_btn.configure(state="disabled")

        def work(conn):
            with conn, conn.cursor() as cur:
                rows, boxes = store.sort_for_print(store.unprinted(cur)), ship_box.load(cur, self.box)
                return boxes, rows, store.wms_states(cur, [s.waybill.tracking_no for s in rows]), store.recent_jobs(cur)
        self.task(work, self.show_groups, failed=lambda: self.refresh_btn.configure(state="normal"))

    @staticmethod
    def _key(s: store.Saved):
        return s.dong, s.waybill.brand, s.when, s.waybill.batch, "합포" if s.waybill.is_combined else "단품"

    def show_groups(self, got):
        self.box, self.rows, self.wms, jobs = got
        ready = sum(store.state_of(s, self.wms)[0] == READY for s in self.rows)
        self._badge(1, ready)
        self._badge(4, sum(store.state_of(s, self.wms)[0] in (CHECK, STOP) for s in self.rows))
        self._badge(2, sum(j.status == "stopped" and sent < len(j.plan) for j, sent, _ in jobs))
        self._badge(6, self.box_page.show())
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
        self.cond_text.set(f"적용한 조건: {self.applied}" if self.applied and self.applied.values else "")
        self.odd_title.set(f"자동 출력에서 빠진 송장 {odd:,}건"
                           + (f" (앞 {ODD_ROWS}건만 표시)" if odd > ODD_ROWS else ""))
        for key, c in sorted(counts.items(), key=lambda r: (natural_key(r[0][0]), natural_key(r[0][1]), r[0][2:])):
            iid = self.groups.insert("", "end", values=("☐", key[0] or "미등록", *key[1:], *(f"{n:,}" for n in (c[READY], c[WAITING], c[CHECK] + c[STOP]))))
            self.group_of[iid] = (key, c)
        self._count()
        if error and not self.control:
            self._print_say(error, error=True)

    def name_batch(self, name):
        keys = {self.group_of[i][0] for i in self.groups.selection() if i in self.group_of}
        numbers, actor = [s.waybill.tracking_no for s in self.shown if self._key(s) in keys], self.session.name
        if not numbers:
            self._say("이름을 붙일 묶음을 먼저 고르세요.", error=True)
            return
        self.task(lambda conn: store.set_batch(conn, numbers, name, actor),
                  lambda n: (self._say(f"송장 {len(numbers):,}건의 묶음 이름을 " + (f"'{name}'(으)로 정했습니다." if name else "지웠습니다.")), self.refresh()))

    def _limit(self) -> int | None:
        text = self.limit.get().strip()
        if not text:
            return None
        if not text.isdecimal() or not int(text):
            raise StoreError("'앞에서 n건만'에는 1 이상의 숫자를 넣어 주세요.")
        return int(text)

    def _count(self):
        on = set(self.groups.selection())
        for i in self.group_of:
            self.groups.set(i, "선택", "☑" if i in on else "☐")
        picked = [self.group_of[i][1] for i in on if i in self.group_of]
        n, w = sum(c[READY] for c in picked), sum(c[WAITING] for c in picked)
        n += w if self.include.get() else 0
        try:
            limit = self._limit()
        except StoreError as e:
            self._print_say(str(e), error=True)
            return
        if self.control:
            return
        if not self.group_of:
            self._print_say("조건에 맞는 송장이 없습니다." if self.rows else "뽑을 송장이 없습니다. '파일 넣기'에서 파일을 저장하세요.")
        elif picked and not n and not w:
            self._print_say("고른 묶음은 지금 뽑을 수 없습니다. 이유는 '확인할 송장' 화면에 있습니다.", error=True)
        else:
            self._print_say(f"뽑을 송장 {n:,}건" + (f" 중 앞에서 {limit:,}건" if limit and limit < n else "") + (f" · 확인 전 {w:,}건" + (" 포함" if self.include.get() else " 제외") if w else "")
                            if picked else "왼쪽에서 묶음을 누르세요.")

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
            dpi, send = self._sender(printer, paper)
            send([render_separator("시험", paper, "용지 확인용", dpi, FORMATS[paper])], "송장 용지 확인")

        def done(_):
            if messagebox.askyesno("용지 확인", "시험용 한 장이 잘리지 않고 잘 나왔나요?", parent=self.root):
                save_paper(printer, paper)
                proceed()
            else:
                say("출력하지 않았습니다. 용지와 프린터 설정을 확인하세요.", error=True)
        self.task(work, done, say)

    @staticmethod
    def _picked_ranks(variables, choices) -> list[str]:
        by_name = {v[0]: k for k, v in choices.items()}
        return list(dict.fromkeys(by_name[v.get()] for v in variables if v.get() in by_name))

    def _sort_key(self, variables) -> str:
        return "+".join(self._picked_ranks(variables, SORTS))

    def preview_order(self):
        """고른 묶음이 어떤 순서로 나오는지 종이를 쓰기 전에 보여 준다."""
        keys = {self.group_of[i][0] for i in self.groups.selection() if i in self.group_of}
        allow = (READY, WAITING) if self.include.get() else (READY,)
        try:
            limit = self._limit()
        except StoreError as e:
            self._print_say(str(e), error=True)
            return
        rows = [s for s in self.shown if self._key(s) in keys and store.state_of(s, self.wms)[0] in allow]
        rows = store.sort_for_print(rows, self._picked_ranks(self.p_order, store.ORDERS))[:limit]
        if not rows:
            self._print_say("왼쪽에서 뽑을 수 있는 묶음을 고르세요.", error=True)
            return
        win = self.order_win = tk.Toplevel(self.root)
        win.title("나오는 순서")
        win.geometry("980x640")
        win.transient(self.root)
        ttk.Label(win, text=f"{len(rows):,}건이 이 순서로 나옵니다" + (f" (앞 {ORDER_ROWS}건만 표시)" if len(rows) > ORDER_ROWS else ""),
                  font=(FONT, 13, "bold"), padding=12).pack(anchor="w")
        frame, self.order_list = self._tree(win, [("No.", 56, False), ("동", 60, False), ("판매처", 130, False), ("등록 묶음", 150, False), ("구분", 56, False), ("로케이션", 130, False),
                                                  ("본품", 230, True), ("본품 수량", 90, False)], 12, style="Big.Treeview")
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        for n, s in enumerate(rows[:ORDER_ROWS], 1):
            goods = store.main_items(s)
            name = (goods[0].name if goods else "본품 없음") + (f" 외 {len(goods) - 1}" if len(goods) > 1 else "")
            self.order_list.insert("", "end", values=(n, s.dong or "미등록", s.waybill.brand, f"{s.when} {s.waybill.batch}".strip(), "합포" if s.waybill.is_combined else "단품",
                                                      store.first_location(s)[-1], name, store.main_qty(s)))

    def _set_printing(self, on: bool):
        self.control = Control() if on else None
        for b in (self.print_btn, self.resume_btn, self.refresh_btn):
            b.configure(state="disabled" if on else "normal")
        self.run_text.set("준비하는 중" if on else "출력 대기")
        self.bar.configure(value=0)
        self._show_list()
        for b in (self.pause_btn, self.stop_btn):
            b.configure(state="normal" if on else "disabled")
        self.pause_btn.configure(text="일시정지")

    def _progress(self, done, total):
        self.q.put((lambda v: (self.bar.configure(maximum=max(1, v[1]), value=v[0]), self.run_text.set(f"보내는 중 {v[0]:,} / {v[1]:,}")), (done, total), self.screen))

    def _run(self, printer, work, after=lambda r: None):
        """출력 스레드 시작. work(conn, control)이 (묶음 번호, 결과)를 돌려준다."""
        self._set_printing(True)
        control = self.control
        control.backlog = lambda: ship_print.queued(printer)

        def done(got):
            job_id, r = got
            self._set_printing(False)
            after(r)
            text = f"묶음 {job_id}: 송장 {r.sent:,}건, 종이 {r.sheets:,}장을 프린터로 보냈습니다." + ("" if r.finished else " (중지함)")
            if r.skipped:
                text += f"\n보내지 않은 송장 {len(r.skipped):,}건:" + "".join(f"\n{no} {why}" for no, why in r.skipped[:5]) + ("\n…" if len(r.skipped) > 5 else "")
            self._say(text, error=bool(r.skipped))
            self.refresh()

        def failed():
            self._set_printing(False)
            self.refresh()
        self.task(lambda conn: work(conn, control), done, self._say, failed)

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
        order, items = self._picked_ranks(self.p_order, store.ORDERS), self._picked_ranks(self.p_sort, SORTS)

        count = sum(store.state_of(s, self.wms)[0] in allow for s in rows)
        count = min(count, limit or count)
        if not printer or not count:
            self._print_say("프린터를 고르세요." if not printer else "고른 묶음에 지금 뽑을 수 있는 송장이 없습니다.", error=True)
            return
        if not messagebox.askokcancel("출력 확인", f"송장 {count:,}건을 '{printer}'({paper})로 뽑습니다.\n조건: {now if now.values else '없음'}\n순서: {' → '.join(store.ORDERS[k][0] for k in order)}\n\n"
                                      "다른 곳(KSE 등)에서 이미 뽑은 송장이 아닌지 확인하세요.", parent=self.root):
            return
        save_order(order, items)

        def proceed():
            def work(conn, control):
                dpi, send = self._sender(printer, paper)
                ordered = store.sort_for_print(rows, order)
                state = store.current_states(conn, [s.waybill.tracking_no for s in rows])      # 화면을 띄운 뒤 바뀐 것을 뺀다
                plan = [s.waybill.tracking_no for s in ordered if state[s.waybill.tracking_no][0] in allow][:limit]
                if not plan:
                    raise StoreError("고른 묶음에 지금 뽑을 수 있는 송장이 없습니다.")
                with conn, conn.cursor() as cur:
                    job_id = store.create_job(cur, plan, printer, paper, item_sort, self.pc, actor)
                return job_id, run_job(conn, job_id, actor, dpi, send, control, self._progress, allow=allow, check=session.verify, boxes=self.box)
            self._run(printer, work)
        self._paper_ready(printer, paper, proceed, self._print_say)

    def start_resume(self):
        job = self._picked_job()
        text = self.last_no.get().strip()
        if not job or not text.isdigit() or int(text) > len(job.plan):
            self._say("묶음을 고르고, 마지막으로 제대로 나온 No.를 넣으세요. 하나도 안 나왔으면 0입니다.", error=True)
            return
        after, session = int(text), self.session
        if after == len(job.plan):
            self._say("이 묶음의 마지막 번호입니다. 더 뽑을 것이 없습니다.")
            return
        if not messagebox.askokcancel("이어 뽑기", f"묶음 {job.id}의 No.{after + 1}부터 {len(job.plan)}까지 {len(job.plan) - after:,}건을\n'{job.printer}'({job.paper})로 뽑습니다.\n"
                                      f"No.{after + 1} 뒤로 이미 나온 라벨이 있으면 버려 주세요.", parent=self.root):
            return

        def work(conn, control):
            dpi, send = self._sender(job.printer, job.paper)
            return job.id, run_job(conn, job.id, session.name, dpi, send, control, self._progress, after=after, check=session.verify, boxes=self.box)
        self._run(job.printer, work)

    def pause(self):
        if self.control.go.is_set():
            self.control.go.clear()
            self.pause_btn.configure(text="계속")
            self._say("이미 보낸 라벨(최대 400장쯤)까지 나오고 기다립니다.")
        else:
            self.control.go.set()
            self.pause_btn.configure(text="일시정지")

    def stop(self):
        self.control.stop()
        self._say("이미 보낸 라벨(최대 400장쯤)까지 나오고 멈춥니다.")

    # ── 재출력 화면 ──
    def _build_reprint(self, tab, printers):
        right = ttk.Frame(tab, padding=16, width=380)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        ttk.Label(right, text="② 재출력 사유", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 6))
        self.reason = tk.StringVar()
        for name, counted in self.reasons:
            ttk.Radiobutton(right, text=name + ("" if counted else "  (횟수에 안 셈)"), value=name, variable=self.reason, style="Ship.TRadiobutton").pack(anchor="w", pady=1)
        ttk.Label(right, text="③ 프린터와 용지", font=(FONT, 13, "bold")).pack(anchor="w", pady=(12, 4))
        self.r_printer, self.r_paper = self._options(right, printers)
        self.r_sort = self._item_ranks(right, "상품 순서")
        ttk.Label(right, text="④ 박스 (바꿀 때만 고르세요)", font=(FONT, 13, "bold")).pack(anchor="w", pady=(12, 4))
        self.r_box = tk.StringVar()
        self.r_boxes = ttk.Combobox(right, textvariable=self.r_box, state="disabled", font=(FONT, 12), height=20)
        self.r_boxes.pack(fill="x")
        self.many_btn = Primary(right, "목록 한꺼번에 재출력", self.start_many, state="disabled")
        self.many_btn.pack(fill="x", pady=(14, 8))
        self.one_btn = ttk.Button(right, text="이 송장만 출력", style="Ship.TButton", command=self.start_one, state="disabled")
        self.one_btn.pack(fill="x")
        self.exclude_btn = ttk.Button(right, text="기록 제외", command=self.toggle_exclude, state="disabled")
        if self.leader:
            self.exclude_btn.pack(side="bottom", fill="x")

        left = ttk.Frame(tab, padding=16)
        left.pack(side="left", fill="both", expand=True)
        head = ttk.Frame(left)
        head.pack(fill="x")
        ttk.Label(head, text="① 송장을 스캔하세요 (이어서 스캔하면 목록에 쌓입니다)", font=(FONT, 13, "bold")).pack(side="left")
        row = ttk.Frame(left)
        row.pack(fill="x", pady=8)
        self.scan = ttk.Entry(row, font=(FONT, 16), width=20)
        self.scan.pack(side="left")
        self.scan.bind("<Return>", lambda e: self.look_up())
        ttk.Button(row, text="여러 번호 붙여넣기", style="Ship.TButton", command=self.paste).pack(side="left", padx=8)
        ttk.Button(row, text="목록 비우기", command=lambda: self.drop_rows(list(self.r_rows))).pack(side="right")
        ttk.Button(row, text="고른 것 빼기", command=lambda: self.drop_rows(self.r_list.selection())).pack(side="right", padx=8)
        frame, self.r_list = self._tree(left, [("송장번호", 150, False), ("동", 56, False), ("판매처", 120, True), ("재출력", 60, False), ("뽑는 방법", 200, True)], 6, "extended", "Big.Treeview")
        frame.pack(fill="both", expand=True)
        self.r_list.tag_configure("single", foreground=COLORS[WARN])
        self.r_list.bind("<<TreeviewSelect>>", self._pick_row)
        self.one_text = tk.StringVar()
        self.one_label = ttk.Label(left, textvariable=self.one_text, font=(FONT, 11), wraplength=560, justify="left")
        self.one_label.pack(anchor="w", pady=8)
        frame, self.one_items = self._tree(left, [("로케이션", 130, False), ("상품명", 380, True), ("수량", 60, False)], 4)
        frame.pack(fill="both", expand=True)
        frame, self.one_history = self._tree(left, [("지난 출력", 120, False), ("종류", 60, False), ("사유", 110, True), ("횟수", 44, False), ("상태", 60, False), ("사람", 80, False), ("PC", 90, False)], 3)
        frame.pack(fill="both", expand=True, pady=(8, 0))
        self.one, self.asked = None, 0
        self.r_rows: dict[str, tuple] = {}                     # 송장번호 → (동, 판매처, 상태, 이유, 지난 출력 수, 재출력 횟수, 제외)

    # ── 여러 건 목록 ──
    @staticmethod
    def _together(row) -> bool:
        """한꺼번에 재출력해도 되는가: 뽑은 적 있고, 배송 처리·취소·보류가 아님."""
        return row[2] in (READY, WAITING) and row[4] > 0

    def _show_list(self):
        for no, row in self.r_rows.items():
            how = "같이 재출력" if self._together(row) else f"한 건씩: {row[3]}" if row[2] in (CHECK, STOP) else "한 건씩: 아직 안 뽑음"
            values, tags = (no, row[0] or "미등록", row[1], f"{row[5]}회", how), () if self._together(row) else ("single",)
            if self.r_list.exists(no):
                self.r_list.item(no, values=values, tags=tags)
            else:
                self.r_list.insert("", "end", iid=no, values=values, tags=tags)
        n = sum(self._together(r) for r in self.r_rows.values())
        self.many_btn.configure(text=f"목록 {n:,}건 한꺼번에 재출력" if n else "목록 한꺼번에 재출력", state="normal" if n and not self.control else "disabled")

    def drop_rows(self, numbers):
        for no in list(numbers):
            self.r_rows.pop(no, None)
            if self.r_list.exists(no):
                self.r_list.delete(no)
        if self.one and self.one[0].waybill.tracking_no not in self.r_rows:
            self._clear_one()
            self._one_say("")
        self._show_list()
        self.scan.focus_set()

    def _pick_row(self, _event):
        picked = self.r_list.selection()
        if len(picked) == 1 and not (self.one and self.one[0].waybill.tracking_no == picked[0]):
            self.look_up(picked[0])

    def paste(self):
        win = tk.Toplevel(self.root)
        win.title("여러 번호 붙여넣기")
        win.transient(self.root)
        ttk.Label(win, text="송장번호를 붙여넣으세요. 엑셀에서 복사한 것도 됩니다.", font=(FONT, 11), padding=12).pack(anchor="w")
        box = tk.Text(win, width=40, height=14, font=(FONT, 11))
        box.pack(padx=12)

        def ok():
            text = box.get("1.0", "end")
            win.destroy()
            self.add_text(text)
        ttk.Button(win, text="목록에 담기", style="Ship.TButton", command=ok).pack(pady=12)
        box.focus_set()

    def add_text(self, text):
        numbers = re.findall(r"K\d{13}(?!\d)", text.upper())
        if numbers:
            self.add_many(numbers)
        else:
            self._say("붙여넣은 글에서 송장번호(K와 숫자 13자리)를 찾지 못했습니다.", error=True)

    def add_many(self, numbers):
        numbers = [no for no in dict.fromkeys(numbers) if no not in self.r_rows]
        if len(self.r_rows) + len(numbers) > LIST_MAX:
            self._say(f"목록에는 {LIST_MAX}건까지 담을 수 있습니다. 담지 않았습니다.", error=True)
            return

        def work(conn):
            states = store.current_states(conn, numbers)
            with conn, conn.cursor() as cur:
                saved, counts = store.load_saved(cur, numbers), store.print_counts(cur, numbers)
            return {no: (saved[no].dong, saved[no].waybill.brand, *states[no], *counts.get(no, (0, 0)), saved[no].excluded) for no in numbers if no in saved}

        def done(rows):
            self.r_rows.update(rows)
            self._show_list()
            lost = [no for no in numbers if no not in rows]
            self._say(f"목록에 {len(rows):,}건을 담았습니다." + (f" 저장된 적 없는 번호 {len(lost):,}건은 뺐습니다: {', '.join(lost[:5])}" if lost else ""), error=bool(lost))
        self.task(work, done)

    def start_many(self):
        numbers = [no for no, row in self.r_rows.items() if self._together(row)]
        reason, printer, paper, item_sort, session = self.reason.get(), self.r_printer.get(), self.r_paper.get(), self._sort_key(self.r_sort), self.session
        if not reason:
            messagebox.showwarning("재출력 사유", "재출력 사유를 골라 주세요.", parent=self.root)
            return
        if not printer or not numbers:
            self._say("프린터를 고르세요." if numbers else "한꺼번에 뽑을 송장이 없습니다.", error=True)
            return
        left = len(self.r_rows) - len(numbers)
        if not messagebox.askokcancel("한꺼번에 재출력", f"송장 {len(numbers):,}건을 '{printer}'({paper})로 재출력합니다.\n사유: {reason}"
                                      + (f"\n\n한 건씩 확인할 {left:,}건은 목록에 남깁니다." if left else "") + "\n\n먼저 나온 라벨은 버려 주세요.", parent=self.root):
            return

        def after(r):
            skipped = {no for no, _ in r.skipped}
            self.reason.set("")
            if r.finished:
                self.drop_rows([no for no in numbers if no not in skipped])

        def proceed():
            def work(conn, control):
                dpi, send = self._sender(printer, paper)
                return print_many(conn, numbers, reason, printer, paper, item_sort, self.pc, session.name, dpi, send, control, self._progress, session.verify, boxes=self.box)
            self._run(printer, work, after)
        self._paper_ready(printer, paper, proceed, self._say)

    # ── 한 건 ──

    def _one_say(self, text, error=False):
        self.one_text.set(text)
        self.one_label.configure(foreground=COLORS[BLOCK] if error else COLORS[OK])

    def _clear_one(self):
        self.one = None
        self.r_box.set("")
        self.r_boxes.configure(state="disabled")
        for b in (self.one_btn, self.exclude_btn):
            b.configure(state="disabled")
        for tree in (self.one_items, self.one_history):
            tree.delete(*tree.get_children())

    def look_up(self, tracking=None):
        no = tracking or clean_scan(self.scan.get())
        self.scan.delete(0, "end")
        self._clear_one()
        if not no:
            return
        if not re.fullmatch(r"K\d{13}", no):                    # 주문번호·장바구니번호로 찾기
            self.search(no)
            return
        self.asked += 1                                        # 연달아 스캔하면 마지막 것만 화면에 보인다
        mine = self.asked

        def work(conn):
            with conn, conn.cursor() as cur:
                saved = store.load_saved(cur, [no]).get(no)
                if not saved:
                    raise StoreError(f"{no}: 저장된 송장이 아닙니다. 파일을 먼저 저장하거나 번호를 확인하세요.")
                saved.superseded = bool(store.superseded(cur, [no]))
                self.box = ship_box.load(cur, self.box)
                return saved, store.state_of(saved, store.wms_states(cur, [no])), store.history(cur, no)
        self.task(work, lambda got: self.show_one(got) if mine == self.asked else None,
                  lambda *a, **k: self._one_say(*a, **k) if mine == self.asked else None)

    def search(self, text):
        def work(conn):
            with conn, conn.cursor() as cur:
                return store.find(cur, text)

        def done(numbers):
            if len(numbers) == 1:
                self.look_up(numbers[0])
            elif numbers:
                self.add_many(numbers)
            else:
                self._one_say(f"{text}: 저장된 송장·주문·장바구니 번호가 아닙니다.", error=True)
        self.task(work, done, self._one_say)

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
        if self.box.ready:
            pick = self.box.pick(ship_box.key_of(w.items))
            text += f"\n박스: {pick.label}" + (f" ({pick.why})" if pick.why else "")
            self.r_boxes.configure(state="readonly", values=self.box.names)
            self.r_box.set(pick.name)
        self._one_say(text, error=state in (CHECK, STOP))
        self.r_rows[w.tracking_no] = (s.dong, w.brand, state, why, len(logs), counted, s.excluded)
        self._show_list()
        self.r_list.selection_set(w.tracking_no)
        self.r_list.see(w.tracking_no)
        self.exclude_btn.configure(state="normal", text="제외 되돌리기" if s.excluded else "기록 제외")
        if not s.excluded and (logs or state != STOP):           # 막힌 송장의 처음 출력은 여기서도 안 된다
            self.one_btn.configure(state="normal", text="이 송장만 재출력" if logs else "이 송장 처음 출력")

    def start_one(self):
        s, (state, why), logs = self.one
        no, reason, actor = s.waybill.tracking_no, (self.reason.get() or None) if logs else None, self.session.name
        if logs and not reason:
            messagebox.showwarning("재출력 사유", "재출력 사유를 골라 주세요.", parent=self.root)
            return
        pick, key, new_box = self.box.pick(ship_box.key_of(s.waybill.items)), ship_box.key_of(s.waybill.items), self.r_box.get()
        if new_box == pick.name or not key:
            new_box = ""
        if reason == "박스 변경" and self.box.ready and not new_box:
            messagebox.showwarning("박스 변경", "④에서 바꿀 박스를 골라 주세요.", parent=self.root)
            return
        if new_box and not messagebox.askyesno("박스 바꾸기", f"박스를 {pick.name or '모름'} → {new_box}(으)로 바꿉니다.\n다음부터 같은 상품·수량의 송장에도 {new_box}(이)가 찍힙니다.", parent=self.root):
            return
        if state in (CHECK, STOP) and not messagebox.askyesno("확인", f"{state}: {why}\n\n그래도 뽑을까요?", parent=self.root, default="no"):
            return
        printer, paper, item_sort = self.r_printer.get(), self.r_paper.get(), self._sort_key(self.r_sort)

        def proceed():
            self.one_btn.configure(state="disabled")

            def work(conn):
                dpi, send = self._sender(printer, paper)
                if store.current_states(conn, [no])[no] != (state, why):
                    raise StoreError(f"{no}: 조회한 뒤 상태가 바뀌었습니다. 다시 스캔해 주세요.")
                if new_box:
                    ship_box.set_combo(conn, key, new_box, actor)
                return print_one(conn, no, reason, printer, paper, item_sort, self.pc, actor, dpi, send, unconfirmed=state != READY, boxes=self.box)

            def done(sheets):
                self._say(f"{no}: {sheets}장을 프린터로 보냈습니다.")
                self.reason.set("")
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
            self.task(lambda conn: self._logout(conn, session), lambda _: self.root.destroy(), lambda *a, **k: None, self.root.destroy)
        else:
            self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Main(window)
    window.mainloop()
