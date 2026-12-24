"""송장 시스템 화면 — 파일·검사 (AX-20261029-01 2단계).

실행: py -3 ship_app.py
아직 출력하지 않는다. 파일을 읽어 검사 결과와 라벨 모양을 보여 주고, 이지어드민 업로드용 엑셀을 만든다.
DB는 판매처별 동과 피킹존 위치만 읽는다. 연결하지 못하면 둘 없이 동작한다.
"""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from datetime import date
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from ship_check import MARKET_NAMES, NO_BRAND, Result, check, fill_locations, gift_summary, resolve_channels, to_label
from ship_db import DbError, load_choices, load_maps, save_choices
from ship_files import FileError, Loaded, Waybill, load
from ship_items import DEFAULT_SORT, SORTS
from ship_render import FORMATS, render
from ship_upload import make_upload

MAX_ROWS = 3000                        # 목록에 한 번에 보일 줄 수 (건수 계산은 전체로 한다)
PREVIEW = (420, 640)
FONT = "맑은 고딕"
BLOCK, WARN, OK = "막음", "경고", "정상"
COLORS = {BLOCK: "#B3261E", WARN: "#8A5A00", OK: "#1B1F24"}


def state_of(block, warn) -> str:
    return BLOCK if block else WARN if warn else OK


class App:
    def __init__(self, root, host=None, on_save=None):
        """host가 있으면 그 틀 안에 그린다(ship_main). on_save(송장들, 판매처→동)가 있으면 저장 단추를 보인다."""
        self.root, self.host, self.on_save = root, host or root, on_save
        if host is None:
            root.title("송장 시스템 — 파일·검사")
            root.geometry("1280x800")
            root.minsize(1080, 640)
        self.result: Result | None = None
        self.loaded: Loaded | None = None
        self.dongs: dict[str, str] | None = None    # 판매처 → 동. DB에 연결하지 못하면 None
        self.unknown: dict[str, list[Waybill]] = {}
        self.once: dict[str, str] = {}             # 이번 파일에만 쓰는 판매처 (별칭도 점포 번호도 없는 송장)
        self.only: set[str] | None = None          # 사은품 요약에서 고른 송장만 볼 때
        self.selected: Waybill | None = None
        self.pages: list[Image.Image] = []
        self.page = 0
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.box_of = lambda w: ""                 # ship_main이 박스 이름을 넣어 준다
        self._style()
        self._build()

    # ── 화면 ──
    def _style(self):
        s = ttk.Style(self.root)
        s.configure("Ship.Treeview", font=(FONT, 10), rowheight=26)
        s.configure("Ship.Treeview.Heading", font=(FONT, 10, "bold"))
        s.configure("Ship.TButton", font=(FONT, 10), padding=(12, 6))
        s.configure("Ship.TNotebook.Tab", font=(FONT, 10), padding=(12, 6))

    def _build(self):
        top = ttk.Frame(self.host, padding=(16, 12, 16, 4))
        top.pack(fill="x")
        self.btn = ttk.Button(top, text="파일 고르기", style="Ship.TButton", command=self.choose)
        self.btn.pack(side="left")
        self.up_btn = ttk.Button(top, text="업로드 파일 만들기", style="Ship.TButton", command=self.upload)
        self.up_btn.pack(side="left", padx=(8, 0))
        if self.on_save:
            ttk.Button(top, text="저장하고 출력 화면으로 ▶", style="Ship.TButton", command=self.save).pack(side="left", padx=(8, 0), before=self.up_btn)
        self.status = tk.StringVar(value="KSE 주문 파일(53열)과 이지어드민 원본을 한 번에 골라 주세요. 여러 개도 됩니다.")
        self.status_label = ttk.Label(top, textvariable=self.status, font=(FONT, 10), wraplength=860)
        self.status_label.pack(side="left", padx=12)
        self.summary = tk.StringVar()
        self.summary_label = ttk.Label(self.host, textvariable=self.summary, font=(FONT, 13, "bold"), padding=(16, 4))
        self.summary_label.pack(fill="x")
        self.ask = ttk.Frame(self.host, padding=(16, 2))              # 판매처를 정하지 못했을 때만 보인다
        self.ask_text = tk.StringVar()
        ttk.Label(self.ask, textvariable=self.ask_text, font=(FONT, 10), foreground=COLORS[WARN]).pack(side="left")
        self.pick = ttk.Combobox(self.ask, state="readonly", width=24, font=(FONT, 10))
        self.pick.pack(side="left", padx=8)
        ttk.Button(self.ask, text="이 판매처로 정하기", command=self.choose_channel).pack(side="left")

        body = ttk.Frame(self.host, padding=(16, 4, 16, 12))
        body.pack(fill="both", expand=True)
        right = ttk.Frame(body, width=PREVIEW[0])
        right.pack(side="right", fill="y", padx=(16, 0))
        right.pack_propagate(False)
        self.tabs = ttk.Notebook(body, style="Ship.TNotebook")
        self.tabs.pack(side="left", fill="both", expand=True)
        self._build_list()
        self._build_gifts()
        self._build_missing()
        self._build_preview(right)

    def _tree(self, parent, columns, **kw):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], style="Ship.Treeview", selectmode="browse", **kw)
        for name, width, stretch in columns:
            tree.heading(name, text=name)
            tree.column(name, width=width, minwidth=40, stretch=stretch)
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def _build_list(self):
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text="송장 목록")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 8))
        self.filter = tk.StringVar(value="전체")
        for name in ("전체", BLOCK, WARN, OK, "단품", "합포"):
            ttk.Radiobutton(bar, text=name, value=name, variable=self.filter, command=self.fill_list).pack(side="left", padx=(0, 8))
        ttk.Label(bar, text="찾기", font=(FONT, 10)).pack(side="left", padx=(4, 4))
        self.find = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.find, width=16, font=(FONT, 10))
        entry.pack(side="left")
        entry.bind("<Return>", lambda e: self.fill_list())
        self.only_btn = ttk.Button(bar, text="사은품 조건 풀기", command=self.clear_only)
        self.count = tk.StringVar()
        ttk.Label(tab, textvariable=self.count, font=(FONT, 9)).pack(side="bottom", anchor="w", pady=(6, 0))
        self.tree = self._tree(tab, [("상태", 50, False), ("송장번호", 116, False), ("주문번호", 116, False),
                                     ("동", 44, False), ("구분", 48, False), ("줄", 36, False), ("확인할 내용", 140, True)], show="headings")
        for state, color in COLORS.items():
            self.tree.tag_configure(state, foreground=color)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

    def _build_gifts(self):
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text="사은품 요약")
        ttk.Label(tab, text="숫자를 두 번 누르면 그 송장만 목록에 나옵니다. 빠진 송장은 시책 조건에 맞는지 확인하세요.", font=(FONT, 9)).pack(anchor="w", pady=(0, 6))
        self.gifts = self._tree(tab, [("들어간 송장", 100, False), ("빠진 송장", 100, False)], show="tree headings")
        self.gifts.heading("#0", text="판매처 · 사은품")
        self.gifts.column("#0", width=400, stretch=True)
        self.gifts.bind("<Double-1>", self.on_gift)
        self.gift_sets: dict[str, tuple[set[str], set[str]]] = {}      # (들어간, 빠진)

    def _build_missing(self):
        self.missing_tab = tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text="KSE에 빠진 주문")
        self.missing_note = tk.StringVar(value="이지어드민 원본을 함께 넣으면 확인합니다.")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, textvariable=self.missing_note, font=(FONT, 10), wraplength=520).pack(side="left")
        ttk.Button(bar, text="목록 복사", command=self.copy_missing).pack(side="right")
        self.missing = self._tree(tab, [("주문번호", 170, False), ("장바구니번호", 170, False), ("관리번호", 90, False),
                                        ("파일", 200, True)], show="headings")

    def _build_preview(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(4, 8))
        self.sort = tk.StringVar(value=SORTS[DEFAULT_SORT][0])
        self.format = tk.StringVar(value="90x60")
        for title, var, values, width in (("상품 정렬", self.sort, [v[0] for v in SORTS.values()], 22),
                                          ("용지", self.format, list(FORMATS), 9)):
            ttk.Label(bar, text=title, font=(FONT, 10)).pack(side="left", padx=(0, 4))
            box = ttk.Combobox(bar, textvariable=var, values=values, state="readonly", width=width, font=(FONT, 10))
            box.pack(side="left", padx=(0, 12))
            box.bind("<<ComboboxSelected>>", lambda e: self.draw_label())
        self.canvas = tk.Label(parent, bg="#D5D9DE", text="송장을 고르면 라벨 모양이 나옵니다.", font=(FONT, 10))
        self.canvas.pack(fill="both", expand=True)
        nav = ttk.Frame(parent)
        nav.pack(pady=(8, 0))
        self.prev_btn = ttk.Button(nav, text="이전 장", command=lambda: self.turn(-1), state="disabled")
        self.prev_btn.pack(side="left")
        self.page_text = tk.StringVar()
        ttk.Label(nav, textvariable=self.page_text, font=(FONT, 10), width=12, anchor="center").pack(side="left")
        self.next_btn = ttk.Button(nav, text="다음 장", command=lambda: self.turn(1), state="disabled")
        self.next_btn.pack(side="left")

    # ── 파일 읽기 (화면이 멈추지 않게 따로) ──
    def choose(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="KSE 주문 파일과 이지어드민 원본 고르기",
                                            filetypes=[("엑셀 파일", "*.xlsx *.xls"), ("모든 파일", "*.*")])
        if paths:
            self.open_files(paths)

    def open_files(self, paths):
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        self._say(f"파일 {len(paths)}개를 읽는 중입니다…")

        def work():
            try:
                loaded = load(paths)
                try:
                    maps = load_maps()
                    dongs, n = maps.dongs, fill_locations(loaded.waybills, maps.zones)
                    note = f"KSE 파일의 빈 위치 {n:,}개를 피킹존 자료({maps.zones_at})로 채움" if n else ""
                except DbError as e:
                    dongs, note = None, str(e)
                self.q.put((loaded, dongs, note))
            except FileError as e:
                self.q.put(str(e))
            except Exception as e:                  # 읽기 실패로 화면이 멈춘 채 남지 않게
                self.q.put(f"처리하지 못했습니다 ({type(e).__name__}).")
        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll)

    def _poll(self):
        try:
            got = self.q.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll)
            return
        self.busy = False
        self.btn.configure(state="normal")
        if isinstance(got, str):                    # 실패하면 이전 결과를 남겨 두지 않는다
            self.loaded, self.dongs = None, None
            self.analyze()
            self._say(got, error=True)
        else:
            self.loaded, self.dongs, note = got
            self.once = {}
            self.analyze()
            self._say(" · ".join(f"{kind} {name} {n:,}줄" for name, kind, n in self.loaded.files) + (f"\n{note}" if note else ""))

    def _say(self, text, error=False):
        self.status.set(text)
        self.status_label.configure(foreground=COLORS[BLOCK] if error else COLORS[OK])

    # ── 판매처 정하기 ──
    def analyze(self):
        """읽은 파일을 판매처 → 검사 → 화면 순서로 처리한다."""
        self.unknown = {}
        if self.loaded and self.dongs is not None:
            self.unknown = resolve_channels(self.loaded.waybills, self.dongs, {**load_choices(), **self.once})
        self.ask.pack_forget()
        if self.unknown:
            key, group = next(iter(self.unknown.items()))
            market, alias, shop = key.split("|")
            word = MARKET_NAMES.get(market, market)
            names = sorted(self.dongs, key=lambda c: (not c.startswith(word), c))
            what = " · ".join(v for v in (group[0].market, alias, shop and f"점포 {shop}") if v)
            self.ask_text.set(f"판매처를 정하지 못한 송장 {len(group):,}건 ({what}):")
            self.pick.configure(values=[f"{n} ({self.dongs[n]})" for n in names])
            self.pick.set("")
            self.pick_names = names
            self.ask.pack(fill="x", after=self.summary_label)
        self.show(check(self.loaded, self.dongs) if self.loaded else None)

    def choose_channel(self):
        n = self.pick.current()
        if self.unknown and n >= 0:
            key = next(iter(self.unknown))
            if key.endswith("||"):                  # 마켓만 아는 송장: 기억해 두면 다음의 다른 판매처 송장까지 여기로 간다
                self.once[key] = self.pick_names[n]
                self.analyze()
                return
            try:
                save_choices({**load_choices(), key: self.pick_names[n]})
            except OSError as e:
                self._say(f"정한 판매처를 저장하지 못했습니다 ({type(e).__name__}).", error=True)
                return
            self.analyze()

    # ── 출력용 저장 ──
    def save(self):
        if not self.result:
            self._say("먼저 파일을 골라 주세요.", error=True)
        elif self.dongs is None:
            self._say("DB에 연결하지 못해 동을 모르는 상태입니다. 파일을 다시 골라 주세요.", error=True)
        else:
            skip = {w.tracking_no for group in self.unknown.values() for w in group}
            if skip and not messagebox.askyesno(
                    "판매처를 모르는 송장", f"판매처를 정하지 못한 송장 {len(skip):,}건은 빼고 저장할까요?\n\n" + "\n".join(sorted(skip)[:8])
                    + ("\n…" if len(skip) > 8 else "") + "\n\n뺀 송장은 이 프로그램에서 출력되지 않습니다.", parent=self.root):
                self._say("위에서 판매처를 먼저 정해 주세요.", error=True)
                return
            good = [w for w, block, _ in self.result.rows if not block and w.tracking_no not in skip]
            left = len(self.result.rows) - len(good)
            self._say(f"송장 {len(good):,}건을 저장합니다." + (f" 막음·판매처 모름 {left:,}건은 저장하지 않습니다." if left else ""), error=bool(left))
            self.on_save(good, self.dongs)

    # ── 이지어드민 업로드 파일 ──
    def upload(self):
        paths = self.loaded.uploads if self.loaded else []
        if not paths:
            paths = filedialog.askopenfilenames(parent=self.root, title="KSE 목록(26열) 고르기", filetypes=[("엑셀 파일", "*.xlsx")])
        if paths:
            self.make_uploads(paths)

    def make_uploads(self, paths):
        lines, failed = [], False
        for path in paths:
            try:
                made = make_upload(path)
            except FileError as e:
                failed = True
                lines.append(str(e))
                continue
            lines.append(f"만듦: {os.path.basename(made.path)} ({made.rows:,}줄, 송장 {len(made.trackings):,}건, 원본과 모든 칸 일치)")
            if self.loaded:                         # 라벨로 뽑을 송장과 이지어드민에 올릴 송장이 같은지
                have = {w.tracking_no for w in self.loaded.waybills}
                for n, text in ((len(made.trackings - have), "업로드 파일에만 있는 송장"), (len(have - made.trackings), "KSE 주문 파일에만 있는 송장")):
                    if n:
                        failed = True
                        lines.append(f"  확인: {text} {n:,}건")
            failed = failed or bool(made.warnings)
            lines += [f"  확인: {w}" for w in made.warnings]
        self._say("\n".join(lines), error=failed)

    # ── 결과 보이기 ──
    def show(self, result: Result | None):
        self.result, self.only, self.selected = result, None, None
        self.only_btn.pack_forget()
        self.filter.set("전체")
        self.find.set("")
        for tree in (self.gifts, self.missing):
            tree.delete(*tree.get_children())
        self.gift_sets.clear()
        self.tabs.tab(self.missing_tab, text="KSE에 빠진 주문")
        self.summary.set("")
        self.fill_list()
        self.draw_label()
        if result is None:
            self.missing_note.set("이지어드민 원본을 함께 넣으면 확인합니다.")
            return
        states = [state_of(b, c) for _, b, c in result.rows]
        combined = sum(w.is_combined for w, _, _ in result.rows)
        missing = f"KSE에 빠진 주문 {len(result.missing_orders):,}" if result.orders_checked else "빠진 주문 확인 안 함(원본 없음)"
        self.summary.set(f"송장 {len(states):,}   단품 {len(states) - combined:,}   합포 {combined:,}   |   "
                         f"막음 {states.count(BLOCK):,}   경고 {states.count(WARN):,}   {missing}")
        result_of: dict[str, list[Waybill]] = {}
        for w, _, _ in result.rows:
            result_of.setdefault(w.brand or NO_BRAND, []).append(w)
        for s in gift_summary([w for w, _, _ in result.rows]):
            top = self.gifts.insert("", "end", text=s.brand, values=(f"{s.total:,}", ""), open=True)
            everyone = {w.tracking_no for w in result_of[s.brand]}
            for name, group in [*s.gifts, ("사은품 없음", s.without)]:
                if group:
                    has = {w.tracking_no for w in group}
                    out = everyone - has if group is not s.without else set()
                    iid = self.gifts.insert(top, "end", text=name, values=(f"{len(has):,}", f"{len(out):,}" if out else ""))
                    self.gift_sets[iid] = (has, out)
        for o in result.missing_orders:
            self.missing.insert("", "end", values=(o.order_no, o.cart_no, o.mgmt_no, o.file))
        if result.orders_checked:
            n = len(result.missing_orders)
            self.tabs.tab(self.missing_tab, text=f"KSE에 빠진 주문 ({n:,})")
            self.missing_note.set("이지어드민 원본에는 있는데 KSE 파일에 없는 주문입니다. 보류나 취소된 주문인지 확인하세요."
                                  if n else "빠진 주문이 없습니다.")
        else:
            self.missing_note.set("이지어드민 원본을 넣지 않아 확인하지 못했습니다.")

    def fill_list(self):
        self.tree.delete(*self.tree.get_children())
        if not self.result:
            self.count.set("")
            return
        want, text, shown, total = self.filter.get(), self.find.get().strip(), 0, 0
        for n, (w, block, warn) in enumerate(self.result.rows):
            state = state_of(block, warn)
            kind = "합포" if w.is_combined else "단품"
            if want not in ("전체", state, kind) or (self.only is not None and w.tracking_no not in self.only):
                continue
            if text and not any(text in v for v in (w.tracking_no, *w.orders, *w.cart_nos)):
                continue
            total += 1
            if shown < MAX_ROWS:
                shown += 1
                order = (w.orders[0] if w.orders else "") + (f" 외 {len(w.orders) - 1}" if w.is_combined else "")
                self.tree.insert("", "end", iid=str(n), tags=(state,),
                                 values=(state, w.tracking_no, order, (self.dongs or {}).get(w.brand, ""), kind, len(w.items), " / ".join((*block, *warn))))
        self.count.set(f"{total:,}건" + (f" 중 앞 {MAX_ROWS:,}건만 표시" if total > shown else ""))

    def on_gift(self, event):
        picked = self.gifts.focus()
        if picked in self.gift_sets:
            has, out = self.gift_sets[picked]
            self.only = out if out and self.gifts.identify_column(event.x) == "#2" else has
            self.only_btn.pack(side="right")
            self.filter.set("전체")
            self.find.set("")
            self.fill_list()
            self.tabs.select(0)

    def clear_only(self):
        self.only = None
        self.only_btn.pack_forget()
        self.fill_list()

    def copy_missing(self):
        if self.result and self.result.missing_orders:
            self.root.clipboard_clear()
            self.root.clipboard_append("\n".join(f"{o.order_no}\t{o.cart_no}\t{o.mgmt_no}" for o in self.result.missing_orders))

    # ── 라벨 미리보기 ──
    def on_select(self, _event):
        picked = self.tree.selection()
        if picked:
            self.selected = self.result.rows[int(picked[0])][0]
            self.draw_label()

    def draw_label(self):
        self.pages, self.page, message = [], 0, "송장을 고르면 라벨 모양이 나옵니다."
        if self.selected:
            block = next(b for w, b, _ in self.result.rows if w is self.selected)
            if block:
                message = "출력할 수 없는 송장입니다.\n\n" + "\n".join(block)
            else:
                sort = next(k for k, v in SORTS.items() if v[0] == self.sort.get())
                try:
                    self.pages = render(to_label(self.selected, f"{date.today():%Y-%m-%d}", sort=sort,
                                                   dongs=self.dongs, box=self.box_of(self.selected)), 203,
                                        FORMATS[self.format.get()])
                except ValueError as e:
                    message = str(e)
        self.show_page(message)

    def turn(self, step):
        self.page = max(0, min(len(self.pages) - 1, self.page + step))
        self.show_page()

    def show_page(self, message=""):
        if self.pages:
            img = self.pages[self.page].convert("L")
            ratio = min(PREVIEW[0] / img.width, PREVIEW[1] / img.height, 1)
            img = img.resize((round(img.width * ratio), round(img.height * ratio)), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(img, master=self.root)
            self.canvas.configure(image=self.photo, text="")
        else:
            self.canvas.configure(image="", text=message)
        n = len(self.pages)
        self.page_text.set(f"{self.page + 1} / {n}장" if n else "")
        self.prev_btn.configure(state="normal" if self.page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.page < n - 1 else "disabled")


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()
