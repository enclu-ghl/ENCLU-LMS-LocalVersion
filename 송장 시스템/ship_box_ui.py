"""박스 화면 — 박스를 모르는 조합을 정하고 상품 크기와 박스 규격을 고친다 (AX-20261029-01). 누구나 고칠 수 있고 기록이 남는다."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

import ship_box as box
from ship_app import COLORS, FONT, OK, WARN

STATES = {box.UNKNOWN: "박스 확인", box.CALC: "계산 추천", box.FIXED: "지정됨"}
MAX_ROWS = 500


def read_size(values) -> box.Size:
    try:
        size = tuple(float(v.strip()) for v in values)
    except ValueError:
        raise box.StoreError("가로·세로·높이를 숫자(cm)로 모두 넣어 주세요.") from None
    if not all(0 < v <= 200 for v in size):
        raise box.StoreError("크기는 0보다 크고 200cm 이하여야 합니다.")
    return size


class BoxPage:
    def __init__(self, main, tab, primary):
        self.m, self.rows, self.key = main, {}, None
        right = ttk.Frame(tab, padding=16, width=400)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        ttk.Label(right, text="② 이 조합의 박스", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 6))
        self.name = tk.StringVar()
        self.names = ttk.Combobox(right, textvariable=self.name, state="readonly", font=(FONT, 13), height=20)
        self.names.pack(fill="x")
        self.set_btn = primary(right, "이 박스로 지정", self.save_combo)
        self.set_btn.pack(fill="x", pady=(8, 4))
        ttk.Label(right, text="다음부터 같은 상품·수량이면 이 박스가 라벨에 찍힙니다.", font=(FONT, 10), wraplength=360).pack(anchor="w")
        ttk.Label(right, text="또는 상품 크기 넣기 (cm)", font=(FONT, 13, "bold")).pack(anchor="w", pady=(20, 6))
        frame, self.items = main._tree(right, [("상품", 170, True), ("수량", 44, False), ("크기", 110, False)], 5)
        frame.pack(fill="x")
        self.items.bind("<<TreeviewSelect>>", self._pick_item)
        line = ttk.Frame(right)
        line.pack(fill="x", pady=8)
        self.size = []
        for title in ("가로", "세로", "높이"):
            ttk.Label(line, text=title, font=(FONT, 11)).pack(side="left", padx=(0, 4))
            entry = ttk.Entry(line, width=5, font=(FONT, 12), justify="right")
            entry.pack(side="left", padx=(0, 10))
            self.size.append(entry)
        ttk.Button(right, text="고른 상품의 크기 저장", style="Ship.TButton", command=self.save_size).pack(fill="x")
        ttk.Button(right, text="박스 규격 보기·고치기", style="Ship.TButton", command=self.open_sizes).pack(side="bottom", fill="x")

        left = ttk.Frame(tab, padding=16)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="① 조합을 누르세요 (송장이 많은 순서)", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(0, 8))
        self.show_state = tk.StringVar(value=box.UNKNOWN)
        for value, text in ((box.UNKNOWN, "박스 확인"), (box.CALC, "계산 추천"), (box.FIXED, "지정됨"), ("", "전체")):
            ttk.Radiobutton(bar, text=text, value=value, variable=self.show_state, command=self.fill, style="Ship.TRadiobutton").pack(side="left", padx=(0, 10))
        self.find = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.find, width=20, font=(FONT, 11))
        entry.pack(side="right")
        entry.bind("<Return>", lambda e: self.fill())
        ttk.Label(bar, text="찾기", font=(FONT, 11)).pack(side="right", padx=6)
        self.text = tk.StringVar()
        ttk.Label(left, textvariable=self.text, font=(FONT, 11), foreground=COLORS[WARN], wraplength=800).pack(side="bottom", anchor="w", pady=(8, 0))
        frame, self.tree = main._tree(left, [("상태", 86, False), ("송장", 60, False), ("박스", 80, False), ("상품", 190, True), ("이유", 150, True)], 14, style="Big.Treeview")
        frame.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._pick)

    # ── 보이기 ──
    def show(self) -> int:
        """아직 안 뽑은 송장을 조합별로 모은다. 박스를 모르는 송장 수를 돌려준다."""
        self.rows = {}
        if self.m.box.ready:
            for s in self.m.rows:
                key = box.key_of(s.waybill.items)
                if key is not None:
                    row = self.rows.setdefault(key, [0, {}, self.m.box.pick(key)])
                    row[0] += 1
                    row[1].update((i.option_code, i.name) for i in s.waybill.items)
        self.names.configure(values=self.m.box.names)
        self.fill()
        return sum(n for n, _, p in self.rows.values() if p.how == box.UNKNOWN)

    def fill(self):
        want, word, keep = self.show_state.get(), self.find.get().strip().casefold(), self.key
        self.tree.delete(*self.tree.get_children())
        self.at, total = {}, 0
        for key, (n, names, p) in sorted(self.rows.items(), key=lambda r: (-r[1][0], r[0])):
            goods = " / ".join(f"{names[c]} ×{q}" for c, q in key)
            if want and p.how != want or word and word not in f"{goods} {box.key_text(key)} {p.name}".casefold():
                continue
            total += 1
            if total <= MAX_ROWS:
                self.at[self.tree.insert("", "end", values=(STATES[p.how], f"{n:,}", p.name, goods, p.why))] = key
        self.text.set("박스 자료(고정 조합·상품 크기)가 아직 없습니다." if not self.m.box.ready
                      else f"조합 {total:,}개" + (f" 중 앞 {MAX_ROWS}개만 표시" if total > MAX_ROWS else "") + (" · 박스를 모르는 조합이 없습니다." if not total and want == box.UNKNOWN else ""))
        self.key = None
        self._detail()
        for iid, key in self.at.items():
            if key == keep:
                self.tree.selection_set(iid)

    def _pick(self, _event):
        picked = self.tree.selection()
        self.key = self.at.get(picked[0]) if picked else None
        self._detail()

    def _detail(self):
        self.items.delete(*self.items.get_children())
        for e in self.size:
            e.delete(0, "end")
        self.name.set("")
        if not self.key:
            self.set_btn.configure(state="disabled")
            return
        _, names, p = self.rows[self.key]
        self.set_btn.configure(state="normal")
        self.name.set(p.name)
        for code, qty in self.key:
            size = self.m.box.items.get(code)
            self.items.insert("", "end", iid=code, values=(names[code], qty, "×".join(f"{v:g}" for v in size) if size else "모름"))
        first = next((c for c, _ in self.key if c not in self.m.box.items), self.key[0][0])
        self.items.selection_set(first)

    def _pick_item(self, _event):
        picked = self.items.selection()
        size = self.m.box.items.get(picked[0]) if picked else None
        for e, v in zip(self.size, size or ("", "", "")):
            e.delete(0, "end")
            e.insert(0, f"{v:g}" if size else "")

    # ── 저장 ──
    def save_combo(self):
        key, name, actor = self.key, self.name.get(), self.m.session.name
        if not key or not name:
            self.m._say("조합과 박스를 고르세요.", error=True)
            return
        self.m.task(lambda conn: box.set_combo(conn, key, name, actor), lambda _: (self.m._say(f"박스를 {name}(으)로 정했습니다."), self.m.refresh()))

    def save_size(self):
        picked, actor = self.items.selection(), self.m.session.name
        if not picked:
            self.m._say("크기를 넣을 상품을 고르세요.", error=True)
            return
        try:
            size = read_size(e.get() for e in self.size)
        except box.StoreError as e:
            self.m._say(str(e), error=True)
            return
        code = picked[0]
        self.m.task(lambda conn: box.set_size(conn, code, size, actor), lambda _: (self.m._say(f"상품 크기를 저장했습니다 ({code})."), self.m.refresh()))

    # ── 박스 규격 ──
    def open_sizes(self):
        win = tk.Toplevel(self.m.root)
        win.title("박스 규격")
        win.transient(self.m.root)
        ttk.Label(win, text="박스 안쪽 크기(cm). 고칠 박스를 누르거나 새 이름을 넣으세요.", font=(FONT, 11), padding=12).pack(anchor="w")
        frame, tree = self.m._tree(win, [("박스", 110, False), ("가로", 70, False), ("세로", 70, False), ("높이", 70, False)], 12, style="Big.Treeview")
        frame.pack(fill="both", expand=True, padx=12)
        for name, size in sorted(self.m.box.sizes.items(), key=lambda s: box.volume(s[1])):
            tree.insert("", "end", values=(name, *(f"{v:g}" for v in size)))
        line = ttk.Frame(win, padding=12)
        line.pack(fill="x")
        entries = []
        for title, width in (("박스", 9), ("가로", 6), ("세로", 6), ("높이", 6)):
            ttk.Label(line, text=title, font=(FONT, 11)).pack(side="left", padx=(0, 4))
            entries.append(ttk.Entry(line, width=width, font=(FONT, 12)))
            entries[-1].pack(side="left", padx=(0, 10))

        def pick(_):
            for e, v in zip(entries, tree.item(tree.selection()[0], "values") if tree.selection() else ()):
                e.delete(0, "end")
                e.insert(0, v)
        tree.bind("<<TreeviewSelect>>", pick)

        def save(active):
            name = entries[0].get().strip()
            try:
                if not name:
                    raise box.StoreError("박스 이름을 넣어 주세요.")
                size = read_size(e.get() for e in entries[1:])
            except box.StoreError as e:
                messagebox.showwarning("박스 규격", str(e), parent=win)
                return
            if not active and not messagebox.askyesno("박스 규격", f"{name}을(를) 계산에서 뺄까요? 이미 지정한 조합은 그대로입니다.", parent=win):
                return
            actor = self.m.session.name
            win.destroy()
            self.m.task(lambda conn: box.set_box(conn, name, size, active, actor),
                        lambda _: (self.m._say(f"박스 규격을 저장했습니다 ({name}{'' if active else ', 사용 안 함'})."), self.m.refresh()))
        ttk.Button(line, text="저장", style="Ship.TButton", command=lambda: save(True)).pack(side="left")
        ttk.Button(line, text="사용 안 함", command=lambda: save(False)).pack(side="left", padx=8)
        self.win, self.win_save, self.win_entries = win, save, entries
