"""송장마다 쓸 박스 고르기 (AX-20261029-01).

순서: ① 고정 조합·단품 지정(사람이 정한 것) ② 상품 크기로 계산 ③ 모르면 '박스 확인'.
고정 조합은 박스추천 프로그램과 같은 표(box_combinations)를 쓴다. 단품 지정은 상품이 하나뿐인 조합이다.
기준값은 12월 실제 송장의 고정 조합(현장에서 쓰는 박스)과 비교해 정했다.
"""
from __future__ import annotations

import itertools
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, Mapping

from ship_model import LabelItem
from ship_store import StoreError, _event

Key = tuple[tuple[str, int], ...]                 # ((옵션코드, 낱개 수), …) 코드순
Size = tuple[float, float, float]

FIXED, CALC, UNKNOWN = "지정", "계산", "모름"
ENVELOPE = "봉투"
ENVELOPES = {ENVELOPE, "안전0", "안전1", "안전2", "소봉투", "대봉투", "특대봉투"}
THIN_CM = 0.5            # 이보다 얇은 상품(마스크팩·샘플지)은 휘므로 길이는 보지 않고 부피만 센다
ENVELOPE_CM3 = 600       # 봉투에 담는 최대 부피
ENVELOPE_THICK_CM = 3.0  # 단품 지정이 없는 상품을 봉투에 넣을 수 있는 최대 두께
PAD_CM = 0.3             # 완충재 여유. 상품마다 가로·세로·높이에 더한다
MAX_PIECES = 60          # 이보다 많으면 배치 계산이 느려 부피로만 본다
FILL = 0.7               # 부피로만 볼 때 박스를 채울 수 있는 비율

# 기본 박스 안쪽 크기(cm). 운영에서는 ship_box 표가 있으면 그것을 쓴다.
DEFAULT_SIZES: dict[str, Size] = {
    "B-16": (16, 12, 9), "B-21": (17, 13, 12), "B-54": (24, 12, 10.3), "B-34": (20, 15, 10), "B-53": (23, 20, 9),
    "C-8": (22, 16, 14), "B-70": (27, 21, 10), "B-56": (24, 20, 12), "C-14": (23, 20, 18), "B-89": (30.5, 21.5, 16),
    "A-13-1": (28, 20, 20), "B-134": (40, 25, 15), "C-133": (36, 36, 12), "C-148": (40, 25, 20), "C-153": (40, 31, 21),
    "B-138": (40, 31, 31),
}


def make_key(pairs: Iterable[tuple[str, int]]) -> Key:
    total: Counter[str] = Counter()
    for code, qty in pairs:
        total[code] += qty
    return tuple(sorted((c, n) for c, n in total.items() if n > 0))


def parse_key(text: str) -> Key:
    """'A+B*2+B*2' → A 1개, B 4개. '*숫자'는 묶음 하나에 든 낱개 수다."""
    pairs = []
    for part in text.split("+"):
        part = part.strip()
        m = re.fullmatch(r"(.+?)\*([0-9]+)", part)
        if part:
            pairs.append((m[1], int(m[2])) if m else (part, 1))
    return make_key(pairs)


def key_text(key: Key) -> str:
    """box_combinations에 넣는 모양. 박스추천 프로그램과 같이 수량만큼 되풀이한다."""
    return "+".join(sorted(code for code, n in key for _ in range(n)))


def key_of(items: Iterable[LabelItem]) -> Key | None:
    """송장 한 건의 조합. 옵션코드가 없는 줄이 하나라도 있으면 None."""
    items = list(items)
    if not items or any(not i.option_code for i in items):
        return None
    return make_key((i.option_code, i.qty) for i in items)


def volume(size: Size) -> float:
    return size[0] * size[1] * size[2]


def packs(items: list[Size], box: Size) -> bool:
    """큰 것부터 바닥에 낮게 놓아 보며 모두 들어가는지 본다. 근사 계산이라 '들어감'만 믿을 수 있다."""
    placed: list[tuple[float, ...]] = []
    points = {(0.0, 0.0, 0.0)}
    for item in items:
        best = None
        for x, y, z in points:
            for w, d, h in set(itertools.permutations(item)):
                if x + w > box[0] + 1e-9 or y + d > box[1] + 1e-9 or z + h > box[2] + 1e-9:
                    continue
                score = (z + h, y + d, x + w, x, y, z)
                if best is not None and score >= best[0]:
                    continue
                if any(x < a + e and a < x + w and y < b + f and b < y + d and z < c + g and c < z + h for a, b, c, e, f, g in placed):
                    continue
                best = (score, (x, y, z, w, d, h))
        if best is None:
            return False
        a, b, c, w, d, h = best[1]
        placed.append(best[1])
        points |= {(a + w, b, c), (a, b + d, c), (a, b, c + h)}
        points.discard((a, b, c))
    return True


@dataclass(frozen=True)
class Pick:
    name: str                    # 박스 이름, 모르면 ''
    how: str                     # FIXED / CALC / UNKNOWN
    why: str = ""                # 모르는 이유

    @property
    def label(self) -> str:
        return "박스 확인" if self.how == UNKNOWN else f"{self.name} 추천" if self.how == CALC else self.name


@dataclass
class Boxes:
    fixed: Mapping[Key, str] = field(default_factory=dict)
    items: Mapping[str, Size] = field(default_factory=dict)            # 옵션코드 → 포장된 크기
    sizes: Mapping[str, Size] = field(default_factory=lambda: dict(DEFAULT_SIZES))
    pad: float = PAD_CM
    mark: tuple = ()                 # 읽었을 때의 표 상태. 그대로면 다시 읽지 않는다
    _memo: dict = field(default_factory=dict, repr=False)

    @property
    def ready(self) -> bool:
        """박스 자료가 하나라도 있는가. 없으면 라벨에 박스 칸을 찍지 않는다."""
        return bool(self.fixed or self.items)

    @property
    def names(self) -> list[str]:
        """고를 수 있는 박스 이름. 작은 것부터, 봉투는 앞에."""
        known = sorted(self.sizes, key=lambda n: volume(self.sizes[n]))
        return [ENVELOPE, *sorted(ENVELOPES - {ENVELOPE}), *known, *sorted(set(self.fixed.values()) - ENVELOPES - set(known))]

    def label(self, items: Iterable[LabelItem]) -> str:
        return self.pick(key_of(items)).label if self.ready else ""

    def pick(self, key: Key | None) -> Pick:
        if key is None:
            return Pick("", UNKNOWN, "옵션코드 없음")
        if key not in self._memo:
            self._memo[key] = self._pick(key)
        return self._memo[key]

    def _pick(self, key: Key) -> Pick:
        if key in self.fixed:
            return Pick(self.fixed[key], FIXED)
        solid = tuple((c, n) for c, n in key if not self._thin(c))
        if solid and solid != key and solid in self.fixed and self._thin_cm3(key) <= 100:
            return Pick(self.fixed[solid], CALC)                       # 얇은 샘플 몇 장은 박스를 바꾸지 않는다
        missing = [c for c, _ in key if c not in self.items]
        if missing:
            return Pick("", UNKNOWN, "크기 모름: " + ", ".join(missing[:3]) + (f" 외 {len(missing) - 3}" if len(missing) > 3 else ""))
        return self._calc(key, solid)

    def _thin(self, code: str) -> bool:
        return code in self.items and min(self.items[code]) <= THIN_CM

    def _thin_cm3(self, key: Key) -> float:
        return sum(volume(self.items[c]) * n for c, n in key if self._thin(c))

    def _calc(self, key: Key, solid: Key) -> Pick:
        total = sum(volume(self.items[c]) * n for c, n in key)
        single = [self.fixed.get(((c, 1),)) for c, _ in solid]
        if total <= ENVELOPE_CM3 and all(b in ENVELOPES or b is None and min(self.items[c]) <= ENVELOPE_THICK_CM
                                         for (c, _), b in zip(solid, single)):
            return Pick(ENVELOPE, CALC)
        floor = max((volume(self.sizes[b]) for b in single if b in self.sizes), default=0)      # 단품 지정보다 작은 박스는 쓰지 않는다
        pieces = sorted((tuple(v + self.pad for v in self.items[c]) for c, n in solid for _ in range(n)), key=volume, reverse=True)
        for name, size in sorted(self.sizes.items(), key=lambda s: volume(s[1])):
            if volume(size) < max(floor, total):
                continue
            if packs(pieces, size) if len(pieces) <= MAX_PIECES else total <= volume(size) * FILL:
                return Pick(name, CALC)
        return Pick("", UNKNOWN, "맞는 박스 없음")


def load(cur, old: Boxes | None = None) -> Boxes:
    """운영 표에서 읽는다. 같은 조합이 여러 번 있으면 나중에 고친 것을 쓴다. old와 달라진 것이 없으면 old를 그대로 돌려준다."""
    cur.execute("SELECT to_regclass('box_combinations') IS NOT NULL AND to_regclass('products') IS NOT NULL, to_regclass('ship_box') IS NOT NULL")
    data, own = cur.fetchone()
    if not data:
        return Boxes()
    marks = []
    for table in ("box_combinations", "products", *(("ship_box",) if own else ())):
        cur.execute(f"SELECT count(*), max(updated_at) FROM {table}")
        marks.append(cur.fetchone())
    if old is not None and old.mark == tuple(marks):
        return old
    cur.execute("SELECT combo_key, box_name FROM box_combinations ORDER BY updated_at NULLS FIRST, combo_key")
    fixed = {parse_key(k): b.strip() for k, b in cur.fetchall()}
    cur.execute("SELECT product_code, width, depth, height FROM products WHERE width > 0 AND depth > 0 AND height > 0")
    items = {code.strip(): (float(w), float(d), float(h)) for code, w, d, h in cur.fetchall()}
    sizes = dict(DEFAULT_SIZES)
    if own:
        cur.execute("SELECT name, width, depth, height FROM ship_box WHERE active")
        sizes = {n: (float(w), float(d), float(h)) for n, w, d, h in cur.fetchall()}
    return Boxes(fixed, items, sizes, mark=tuple(marks))


# ── 고치기 (누구나, 기록이 남는다) ──
def set_combo(conn, key: Key, name: str, actor: str) -> None:
    """이 조합의 박스를 정한다. 이미 있으면 바꾼다."""
    text = key_text(key)
    if not text or not name.strip():
        raise StoreError("조합과 박스를 고르세요.")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT box_name FROM box_combinations WHERE combo_key = %s FOR UPDATE", (text,))
        old = cur.fetchone()
        cur.execute("INSERT INTO box_combinations (combo_key, box_name, updated_at) VALUES (%s, %s, clock_timestamp()) "
                    "ON CONFLICT (combo_key) DO UPDATE SET box_name = EXCLUDED.box_name, updated_at = EXCLUDED.updated_at", (text, name.strip()))
        _event(cur, "box_combo", actor, combo=text, old=old[0] if old else None, new=name.strip())


def set_size(conn, code: str, size: Size, actor: str) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("SELECT width, depth, height FROM products WHERE product_code = %s FOR UPDATE", (code,))
        old = cur.fetchone()
        cur.execute("INSERT INTO products (product_code, width, depth, height, updated_at) VALUES (%s, %s, %s, %s, clock_timestamp()) "
                    "ON CONFLICT (product_code) DO UPDATE SET width = EXCLUDED.width, depth = EXCLUDED.depth, height = EXCLUDED.height, updated_at = EXCLUDED.updated_at", (code, *size))
        _event(cur, "box_product", actor, code=code, old=[float(v) for v in old] if old else None, new=list(size))


def set_box(conn, name: str, size: Size, active: bool, actor: str) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('ship_box') IS NOT NULL")
        if not cur.fetchone()[0]:
            raise StoreError("박스 규격 표가 아직 만들어지지 않았습니다. 관리자에게 알려 주세요.")
        cur.execute("SELECT width, depth, height, active FROM ship_box WHERE name = %s FOR UPDATE", (name,))
        old = cur.fetchone()
        cur.execute("INSERT INTO ship_box (name, width, depth, height, active, updated_at) VALUES (%s, %s, %s, %s, %s, clock_timestamp()) ON CONFLICT (name) DO UPDATE SET "
                    "width = EXCLUDED.width, depth = EXCLUDED.depth, height = EXCLUDED.height, active = EXCLUDED.active, updated_at = EXCLUDED.updated_at", (name, *size, active))
        _event(cur, "box_size", actor, name=name, old=[*map(float, old[:3]), old[3]] if old else None, new=[*size, active])
