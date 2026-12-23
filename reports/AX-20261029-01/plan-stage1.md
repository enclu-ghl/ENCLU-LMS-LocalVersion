# 송장 시스템 1단계(라벨 시험) 개발 계획

작성: Claude, 2026-12-21 (작업번호 AX-20261029-01). 상태: **사용자 승인 (2026-12-21)**. 사용자 요청으로 2026-12-22에 앞당겨 시작 - 작업 1~5 코드 구현(시험 39개 통과, Codex 검토로 스캔 방식·인쇄 영역 검사가 바뀜: `review-check.md`), 프린터 정보 확인 완료. 남은 것은 작업 6(종이 시험).

> **작업하는 에이전트에게:** superpowers:executing-plans로 작업 단위마다 순서대로 진행한다. 체크박스(`- [ ]`)로 진행을 표시한다.

**목표:** 가짜 데이터로 만든 라벨이 용지 5종(90×60, 100×80, 100×150, A4 8칸, A4 4칸)으로 실제 프린터에서 제대로 나오고, 현장 스캐너로 읽히는지, 시간당 몇 장이 나오는지 확인한다.

**구조:** 라벨 내용(순수 자료) → 그리기(PIL 이미지) → Windows 프린터 전송, 세 부분으로 나눈다. 그리기와 출력 코드는 3단계 본 프로그램에서 그대로 쓴다. 시험 도구는 명령줄 프로그램이며 DB와 허브에 연결하지 않는다.

**기술:** Python 3.12 이상(빌드 서버 3.12, 이 PC 3.14), Pillow, pywin32(출력), 표준 `unittest`. 판독 시험에는 `pyzbar`(개발 PC 전용).

**설계서:** `design.md` v0.2의 6장(라벨)과 10장 1단계.

## 공통 조건
- 용지는 설계서 6-0의 5종이고 기본은 90×60이다. 픽셀은 `round(mm * dpi / 25.4)`: 90×60은 203dpi에서 719×480, 300dpi에서 1063×709.
- A4는 접어서 이어진 감열지다(사용자 사진, 12-21). 칸 사이 틈은 없다. **8칸은 줄 높이가 약 8·7·7·8cm로 다르다**(사용자 눈대중, 12-21). 합이 297mm가 되도록 80·68.5·68.5·80mm로 두고 실측 후 상수만 바꾼다. 라벨은 가장 낮은 줄(68.5mm)에 맞춰 한 크기로 그리고 각 칸의 세로 가운데에 놓는다. 4칸은 105×148.5mm로 가정한다.
- A4 칸의 안쪽 여백은 4mm, 낱장 라벨은 2mm.
- 바코드는 CODE128, 값은 송장번호 그대로(`K`+숫자 13자리). 좌우 여백은 막대 폭의 10배, 최소 막대 폭 2점.
- 상품은 절대 말없이 생략하지 않는다. 넘치면 다음 장으로 나누고 모든 장에 바코드를 찍는다.
- 가짜 데이터만 쓴다. 실제 송장번호·브랜드명·개인정보를 코드, 시험, 결과 문서에 넣지 않는다(공개 저장소).
- 운영 DB, `ENCLU_SCM.spec`, 루트 `requirements.txt`, 허브 카드는 건드리지 않는다. 직원 PC에 배포되는 것이 없다.
- 새 폴더 `송장 시스템/`, 모듈 이름은 `ship_`으로 시작한다(허브가 모듈을 이름으로 불러오므로 겹침 방지).
- 시험 실행: `송장 시스템` 폴더에서 `py -3 -B -m unittest discover -s tests -v`
- commit·push는 사용자 확인 후. 아래 "커밋" 단계는 로컬 커밋이며, 시작할 때 한 번 승인받는다.

## 확인된 프린터 (2026-12-21, 서버 PC, 드라이버 값 읽기만 함)
| 이름 | 모델 | 해상도 | 드라이버 기본 용지 | 1단계 사용 |
|---|---|---|---|---|
| 송장 | Xprinter XP-D4601B | 203dpi | 92×60mm | **주 시험 대상.** 90×60·100×80·100×150을 갈아 끼워 사용(사용자, 12-21) |
| 위 프린트·아래 프린트 | TSC TTP-384MT | 300dpi | 213×297mm | **A4 감열지용(사용자 확인)** → A4 8칸·4칸 시험 |
| 001 | Xprinter XP-233B | 203dpi | 79×102mm | 제외(90mm 라벨에 맞지 않음) |

## 특히 볼 것
사용 중에 문제가 되기 쉽지만 놓치기 쉬운 다섯 가지. 각각 담당 작업에 시험을 넣었다.
1. 띄어쓰기 없는 긴 상품명(55자) → 칸을 넘지 않고 두 줄 안에서 `…`로 줄인다. (작업 3)
2. 상품이 정확히 한 장을 채우거나 한 줄 넘칠 때 → 빈 장이 생기거나 줄이 사라지지 않는다. (작업 3)
3. `A-`, `A--1`, 5칸 이상, 공백, 빈 값 로케이션 → 멈추지 않고 원래 값이나 `위치 없음`을 찍는다. (작업 1)
4. 드라이버 용지가 라벨보다 작을 때 → 잘린 바코드를 뽑지 않고 멈추며 이유를 알린다. (작업 4)
5. 스캐너가 끝에 줄바꿈이나 공백을 붙이거나, 한글 입력 상태라 글자가 바뀔 때 → 앞의 것은 정상 처리하고, 뒤의 것은 "한/영 확인"으로 안내한다. (작업 5)

---

### 작업 1: 라벨 자료와 로케이션 나누기

**파일:** 생성 `송장 시스템/ship_model.py`, `송장 시스템/tests/__init__.py`, `송장 시스템/tests/test_ship_model.py`

**제공:**
```python
@dataclass(frozen=True)
class LabelItem:   location: str; name: str; qty: int; is_gift: bool = False
@dataclass(frozen=True)
class LabelData:   tracking_no: str; service: str; region: str; order_no: str; brand: str; market: str
                   items: tuple[LabelItem, ...]; date: str; seq: int; total: int; reprint_count: int = 0
def split_location(value: str | None) -> tuple[str, ...]      # 1~4개
def is_valid_tracking(value: str) -> bool                     # ^K[0-9]{13}$ 전체 일치
def fake_label(n_items: int, seq: int = 1, total: int = 1, reprint_count: int = 0, long_names: bool = False) -> LabelData
```

- [x] **1. 실패하는 시험 작성**
```python
CASES = {"S": ("S",), "FA0605": ("FA0605",), "DI-15": ("DI", "15"), "TF-03-03": ("TF", "03", "03"),
         "AA-05-01-02": ("AA", "05", "01", "02"), " AA-05-01-02 ": ("AA", "05", "01", "02"),
         "A-1-2-3-4": ("A-1-2-3-4",), "A-": ("A-",), "A--1": ("A--1",),
         "": ("위치 없음",), "  ": ("위치 없음",), None: ("위치 없음",)}
def test_split_location(self):
    for value, want in CASES.items():
        with self.subTest(value=value): self.assertEqual(split_location(value), want)
def test_tracking(self):
    self.assertTrue(is_valid_tracking("K0000000000001"))
    for bad in ("K000000000001", "k0000000000001", "K0000000000001\n", "", "0000000000001"):
        with self.subTest(bad=bad): self.assertFalse(is_valid_tracking(bad))
def test_fake_label(self):
    d = fake_label(31, seq=7, total=20)
    self.assertEqual((len(d.items), d.tracking_no, d.seq), (31, "K0000000000007", 7))
```
- [x] **2. 실행해 실패 확인** — `ModuleNotFoundError: ship_model`
- [x] **3. `ship_model.py` 구현.** 나눈 칸 가운데 빈 칸이 있거나 5칸 이상이면 원래 값 하나로 돌려준다. `fake_label`의 송장번호는 `K` + `seq` 13자리, 로케이션은 1·2·3·4칸 형태를 번갈아 쓰고, `long_names=True`면 띄어쓰기 없는 55자 이름을 쓴다.
- [x] **4. 시험 통과 확인**
- [ ] **5. 커밋** — `feat(송장): 라벨 자료 형식과 로케이션 칸 나누기 (AX-20261029-01)`

---

### 작업 2: CODE128 바코드

**파일:** 생성 `송장 시스템/ship_barcode.py`, `송장 시스템/tests/test_ship_barcode.py`

**사용:** `is_valid_tracking` · **제공:**
```python
def code128_values(tracking_no: str) -> list[int]           # 시작·검사·끝 포함. 형식이 틀리면 ValueError
def module_dots(dpi: int) -> int                            # max(2, int(0.38 * dpi / 25.4))
def draw_barcode(tracking_no: str, dpi: int, height_px: int, dots: int | None = None) -> Image.Image  # "1" 모드, 좌우 여백 포함
```

- [x] **1. 실패하는 시험 작성** (값은 2026-12-21 임시 코드로 확인함)
```python
def test_values(self):
    self.assertEqual(code128_values("K0000000000001"), [104, 43, 16, 99, 0, 0, 0, 0, 0, 1, 73, 106])
def test_dots(self):
    self.assertEqual((module_dots(203), module_dots(300)), (3, 4))
def test_width(self):                                        # (134 + 여백 20) × 막대 폭
    self.assertEqual(draw_barcode("K0000000000001", 203, 100).width, 154 * 3)
def test_rejects_bad(self):
    with self.assertRaises(ValueError): code128_values("K123")
def test_too_thin(self):
    with self.assertRaises(ValueError): draw_barcode("K0000000000001", 203, 100, dots=1)
@unittest.skipUnless(find_spec("pyzbar"), "pyzbar 없음 — 판독 시험 못 함")
def test_decodes(self):                                      # dpi 203·300, 송장번호 200개
    for dpi in (203, 300):
        for i in range(200):
            no = f"K{i * 49999999999 % 10**13:013d}"
            img = draw_barcode(no, dpi, round(14 * dpi / 25.4)).convert("L")
            self.assertEqual([r.data.decode() for r in decode(img, symbols=[ZBarSymbol.CODE128])], [no])
```
- [x] **2. 실행해 실패 확인**
- [x] **3. 구현.** 시작 B(104) → `K` → 첫 숫자 → C 전환(99) → 나머지 12자리를 두 자리씩 → 검사값(가중합 mod 103) → 끝(106). 막대 폭 표는 CODE128 표준 107개를 상수로 두고, 개수가 107인지 불러올 때 확인한다.
- [x] **4. 시험 통과 확인.** 판독 시험이 건너뛰어졌다면 통과로 보고하지 않는다.
- [ ] **5. 커밋** — `feat(송장): CODE128 바코드 (AX-20261029-01)`

---

### 작업 3: 라벨 그리기와 여러 장 나누기

**파일:** 생성 `송장 시스템/ship_render.py`, `송장 시스템/tests/test_ship_render.py`

**사용:** 작업 1·2 · **제공:**
```python
@dataclass(frozen=True)
class LabelFormat:   key: str; cell_mm: tuple[float, float]; paper_mm: tuple[float, float]; cols: int; row_mm: tuple[float, ...]; scale: float; margin_mm: float
FORMATS = {"90x60": ((90, 60), (90, 60), 1, (60,), 1.0, 2), "100x80": ((100, 80), (100, 80), 1, (80,), 1.1, 2),
           "100x150": ((100, 150), (100, 150), 1, (150,), 1.3, 2), "a4-8": ((105, 68.5), (210, 297), 2, (80, 68.5, 68.5, 80), 1.1, 4),
           "a4-4": ((105, 148.5), (210, 297), 2, (148.5, 148.5), 1.3, 4)}      # 각 값을 LabelFormat으로 만든다
@dataclass(frozen=True)
class Page:   index: int; count: int; rows: tuple[tuple[LabelItem, tuple[str, ...]], ...]   # (상품, 상품명 1~2줄)
def fit_name(name: str, font, max_px: int, max_lines: int = 2) -> tuple[str, ...]
def paginate(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"]) -> list[Page]
def render(data: LabelData, dpi: int, fmt: LabelFormat = FORMATS["90x60"]) -> list[Image.Image]  # "1" 모드, 한 칸 크기
def compose(cells: Iterable[Image.Image], dpi: int, fmt: LabelFormat) -> Iterator[Image.Image]  # 용지 크기
```

글자 크기(mm): 배송 서비스 4.0 · 로케이션·수량 3.2 · 상품명 2.6 · 나머지 2.4. 글꼴은 `malgunbd.ttf`(강조)와 `malgun.ttf`. 바깥 여백은 `margin_mm`, 바코드 높이 12mm. 칸 너비(mm): 로케이션 4칸 각 6.5, 수량 8, 나머지는 상품명. 다른 용지에서는 이 값에 `scale`을 곱한다(바코드 막대 폭은 곱하지 않는다). 시험 출력에서 조정할 값이므로 파일 위쪽에 상수로 모은다.

- [x] **1. 실패하는 시험 작성**
```python
def test_size(self):
    self.assertEqual([render(fake_label(3), d)[0].size for d in (203, 300)], [(719, 480), (1063, 709)])
def test_no_item_lost(self):                                 # 1~31줄, 짧은/긴 이름, 두 해상도
    for dpi in (203, 300):
        for long in (False, True):
            for n in range(1, 32):
                d = fake_label(n, long_names=long); pages = paginate(d, dpi)
                with self.subTest(dpi=dpi, long=long, n=n):
                    self.assertEqual([r[0] for p in pages for r in p.rows], list(d.items))
                    self.assertTrue(all(p.rows for p in pages))
                    self.assertEqual([(p.index, p.count) for p in pages], [(i + 1, len(pages)) for i in range(len(pages))])
def test_all_formats(self):                                  # 5종 × 두 해상도: 빠짐없음 + 모든 장 판독
    for key, fmt in FORMATS.items():
        for dpi in (203, 300):
            for n in (1, 8, 31):
                d = fake_label(n, long_names=True)
                with self.subTest(key=key, dpi=dpi, n=n):
                    self.assertEqual([r[0] for p in paginate(d, dpi, fmt) for r in p.rows], list(d.items))
                    for img in render(d, dpi, fmt): self.assertEqual(scan(img), [d.tracking_no])
def test_compose_a4(self):
    fmt = FORMATS["a4-8"]; cells = [render(fake_label(1, seq=i), 300, fmt)[0] for i in range(1, 11)]
    sheets = list(compose(cells, 300, fmt))                  # 첫 장 8칸 + 둘째 장 2칸
    self.assertEqual([s.size for s in sheets], [(2480, 3508)] * 2)
    self.assertEqual([len(scan(s)) for s in sheets], [8, 2])
    self.assertEqual(sorted(scan(sheets[0]) + scan(sheets[1])), [f"K{i:013d}" for i in range(1, 11)])
def test_formats_fill_paper(self):                           # 줄 높이 합 = 용지, 라벨은 가장 낮은 줄 이하
    for f in FORMATS.values():
        self.assertAlmostEqual(sum(f.row_mm), f.paper_mm[1]); self.assertLessEqual(f.cell_mm[1], min(f.row_mm))
def test_a4_uneven_rows(self):                               # 칼선(80·148.5·217mm) 위아래 4mm에는 아무것도 없음
    fmt = FORMATS["a4-8"]; cells = [render(fake_label(31, seq=i), 300, fmt)[0] for i in range(1, 9)]
    sheet = ImageOps.invert(next(compose(cells, 300, fmt)).convert("L")); px = lambda mm: round(mm * 300 / 25.4)
    for cut in (80, 148.5, 217):
        self.assertIsNone(sheet.crop((0, px(cut - 4) + 1, sheet.width, px(cut + 4) - 1)).getbbox())
def test_a4_margin_blank(self):                              # 칼선·가장자리에서 4mm 안쪽만 인쇄
    for key in ("a4-8", "a4-4"):
        fmt = FORMATS[key]; m = round(4 * 300 / 25.4)
        for img in render(fake_label(31, long_names=True), 300, fmt):
            x0, y0, x1, y1 = ImageOps.invert(img.convert("L")).getbbox()
            self.assertTrue(x0 >= m and y0 >= m and x1 <= img.width - m and y1 <= img.height - m)
def test_five_short_items_fit_one_page(self):                # 실측 90.5%가 5줄 이하
    self.assertEqual(len(paginate(fake_label(5), 203)), 1)
def test_long_name_two_lines(self):                          # 띄어쓰기 없는 55자
    font = name_font(203); lines = fit_name("가" * 55, font, 300)
    self.assertEqual(len(lines), 2); self.assertTrue(lines[-1].endswith("…"))
    self.assertTrue(all(font.getlength(s) <= 300 for s in lines))
def test_every_page_scans(self):                             # pyzbar 필요
    d = fake_label(31)
    for dpi in (203, 300):
        for img in render(d, dpi):
            self.assertEqual([r.data.decode() for r in decode(img.convert("L"), symbols=[ZBarSymbol.CODE128])], [d.tracking_no])
def test_empty_items_rejected(self):
    with self.assertRaises(ValueError): render(fake_label(0), 203)
```
  `scan(img)`은 시험 파일 안의 도우미로, pyzbar로 읽은 CODE128 값 목록을 돌려준다(pyzbar가 없으면 해당 시험을 건너뜀으로 표시).
  `header_texts(data) -> list[str]`와 `footer_texts(data, page) -> tuple[str, str, str, str]`도 시험한다.
  처음 출력에는 "재출력" 글자가 없고 `reprint_count=2`면 `재출력 2회`가 있다. 바닥글은 `("5종·총 8개", "123/310", "1/2장 · 다음 장 있음", "2027-01-15")` 형식이고, 마지막 장은 `2/2장`이다.
- [x] **2. 실행해 실패 확인**
- [x] **3. 구현.** `fit_name`은 글자 단위로 줄을 바꾸고 폭은 `font.getlength`로 잰다. 행 높이는 이름이 한 줄이냐 두 줄이냐에 따라 달라지고, 남은 높이에 안 들어가면 다음 장으로 넘긴다. 로케이션이 1칸이면 4칸을 합쳐 그리고, 칸보다 넓은 글자는 들어갈 때까지 줄인다. 사은품은 이름 앞에 `[사은품] `을 붙인다. 회색 번짐이 없도록 처음부터 흑백(`"1"`)으로 그린다. `name_font(dpi)`를 제공한다.
  `compose`는 왼쪽 위 1번 칸부터 오른쪽, 다음 줄 순서로 채운다. 줄 위치는 `row_mm`을 누적한 뒤 픽셀로 바꾼다(반올림 오차가 쌓이지 않게). 낱장 용지(1칸)는 받은 이미지를 그대로 돌려준다. 여러 장짜리 송장은 이어지는 칸에 들어간다.
- [x] **4. 시험 통과 확인**
- [x] **5. 눈으로 확인:** 용지 5종마다 1·5·8·31줄, 긴 이름, 재출력 2회를 PNG로 만들어 칸 넘침·겹침을 본다. 사용자에게도 보낸다.
- [ ] **6. 커밋** — `feat(송장): 용지 5종 라벨 그리기와 여러 장 나누기 (AX-20261029-01)`

---

### 작업 4: Windows 프린터로 보내기

**파일:** 생성 `송장 시스템/ship_print.py`, `송장 시스템/requirements-dev.txt`(`Pillow`, `pywin32`, `pyzbar`), `송장 시스템/tests/test_ship_print.py`

**제공:**
```python
class PrintError(Exception): ...
@dataclass(frozen=True)
class PrinterInfo:   name: str; dpi: int; printable_px: tuple[int, int]
def list_printers() -> list[str]
def open_info(name: str, paper_mm: tuple[float, float]) -> PrinterInfo
def check_fits(info: PrinterInfo, image_px: tuple[int, int], margin_px: int) -> None    # 안 맞으면 PrintError
def send(name: str, pages: Iterable[Image.Image], doc_name: str, paper_mm: tuple[float, float], backend=None) -> int   # 보낸 장수
```

- [x] **1. 실패하는 시험 작성.** 실제 프린터 대신 호출 순서를 기록하는 가짜 `backend`(`start_doc`, `start_page`, `draw`, `end_page`, `end_doc`, `abort`)를 쓴다.
```python
def test_send_order(self):
    b = FakeBackend(); self.assertEqual(send("P", [img, img], "t", (90, 60), backend=b), 2)
    self.assertEqual(b.calls, ["start_doc", "start_page", "draw", "end_page", "start_page", "draw", "end_page", "end_doc"])
def test_abort_on_error(self):
    b = FakeBackend(fail_on_draw=2)
    with self.assertRaises(PrintError): send("P", [img, img], "t", (90, 60), backend=b)
    self.assertEqual(b.calls[-1], "abort"); self.assertNotIn("end_doc", b.calls)
def test_too_small_paper(self):                              # 여백(2mm=16px)까지만 잘림 허용
    check_fits(PrinterInfo("P", 203, (703, 470)), (719, 480), 16)
    with self.assertRaises(PrintError): check_fits(PrinterInfo("P", 203, (600, 480)), (719, 480), 16)
```
- [x] **2. 실행해 실패 확인**
- [x] **3. 구현.** pywin32로 용지 크기(`paper_mm`×10, 0.1mm 단위)를 **이번 출력에만** 지정하고, 프린터의 기본 설정은 바꾸지 않는다. 이미지는 늘리거나 줄이지 않고 점 대 점으로 보낸다(막대 폭 유지). `import win32print`는 함수 안에서 하고, 없으면 설치 방법을 담은 `PrintError`를 낸다.
- [x] **4. 시험 통과 확인.** 이어서 `open_info`로 실제 프린터 정보를 읽어 위 프린터 표와 비교한다(출력하지 않음).
- [ ] **5. 커밋** — `feat(송장): Windows 라벨 프린터 전송 (AX-20261029-01)`

---

### 작업 5: 시험 도구

**파일:** 생성 `송장 시스템/ship_label_test.py`, `송장 시스템/tests/test_ship_label_test.py`; 수정 `.gitignore`(`송장 시스템/out/` 추가)

**명령:**
| 명령 | 하는 일 |
|---|---|
| `printers` | 프린터 이름·해상도·용지 표시 |
| `preview --format 90x60 --items 8 [--long] [--reprint 2] --dpi 203` | `out/`에 PNG 저장 |
| `print --printer "송장" --format 90x60 --count 5 --items 3 [--dots 2] --yes` | 순번 1부터 출력. `--format` 기본은 90x60. `--yes`가 없으면 장수만 보여 주고 끝낸다. 한 번에 300장까지 |
| `scan --count 20 [--dots 3]` | 스캔값을 차례로 받아 판정하고 `out/scan_<시각>.csv`에 저장 |

**제공:** `judge_scan(raw: str, expected: set[str]) -> str` (`"정상"`, `"중복"`은 호출 쪽에서 판정, `"다른 번호"`, `"한/영 확인"`, `"형식 오류"`)

- [x] **1. 실패하는 시험 작성**
```python
def test_judge(self):
    e = {"K0000000000001"}
    for raw, want in {"K0000000000001": "정상", " K0000000000001\r\n": "정상", "K0000000000002": "다른 번호",
                      "ㅏ0000000000001": "한/영 확인", "k0000000000001": "한/영 확인", "K123": "형식 오류", "": "형식 오류"}.items():
        with self.subTest(raw=raw): self.assertEqual(judge_scan(raw, e), want)
def test_print_needs_yes(self):                              # send를 가짜로 바꿔 호출되지 않음을 확인
    with mock.patch("ship_label_test.send") as s: main(["print", "--printer", "P", "--count", "5"])
    s.assert_not_called()
def test_count_limit(self):
    with self.assertRaises(SystemExit): main(["print", "--printer", "P", "--count", "301", "--yes"])
```
- [x] **2. 실행해 실패 확인**
- [x] **3. 구현.** `print`는 `--dots`를 `render(..., dots=None)`에 전달한다(작업 3의 `render`에 `dots: int | None = None`을 마지막 인자로 추가하고 `draw_barcode`로 넘긴다). 모두 보내면 "보낸 시간"을 표시하고, 마지막 장이 나온 순간 Enter를 누르게 해 실제 걸린 시간과 시간당 장수를 `out/print_<시각>.csv`에 남긴다.
- [x] **4. 전체 시험 통과 확인**
- [ ] **5. 커밋** — `feat(송장): 라벨 시험 도구 (AX-20261029-01)`

---

### 작업 6: 실제 프린터 시험 (사용자와 함께)

**파일:** 생성 `reports/AX-20261029-01/stage1-result.md`; 수정 `docs/HANDOFF.md`

**먼저:** 실제 라벨지를 쓰고 업무용 프린터를 잠시 사용하므로, 출고가 한가한 시간을 사용자와 정한다. 출력 명령마다 프린터와 장수를 알리고 확인받는다. 시험 라벨에는 `K0000…` 번호만 쓰고, **끝나면 모두 버린다.**

- [x] (2026-12-23, `stage1-result.md`) **1. 모양:** 5건·10장(1·3·5·8·31줄) 출력. 자로 인쇄 위치, 잘림, 흐림, 칸 구분을 확인하고 필요한 크기를 고친다.
- [ ] **2. 판독:** 막대 폭 3점 20장, 2점 20장을 실제 업무용 스캐너로 읽는다.
- [ ] **3. 속도:** 100장을 이어서 뽑아 시간당 장수를 잰다. 바쁜 날 최대치(한 시간 12,173건)에 필요한 프린터 대수를 계산한다.
- [ ] **4. 나머지 용지:** 100×80, 100×150, A4 8칸, A4 4칸을 실제로 쓰는 프린터에서(100×80·100×150은 "송장"에 갈아 끼워, A4는 TSC) 각 5장 뽑아 모양과 판독을 확인한다. 용지를 바꾼 뒤 프린터가 라벨 길이를 다시 맞춰야 하는지와 그 방법을 기록한다. A4는 칸 크기와 여백을 자로 재 `FORMATS`를 고치고, 8칸의 네 줄 높이를 자로 재 `row_mm`을 고치고, 가장자리 칸이 잘리지 않는지, 이어진 용지에서 다음 장으로 갈수록 위치가 밀리지 않는지(5장 연속) 본다. 용지나 프린터가 없어 못 한 것은 "미시험"으로 적는다.
- [ ] **5. 각 동의 XPRINT 1대**에서도 5장을 뽑아 판독을 확인한다. 도구는 폴더 복사가 아니라 개발 환경이 있는 PC에 프린터를 연결해 시험한다. 어려우면 3단계 시험으로 미루고 "미시험"으로 적는다.
- [ ] **6. 기록:** 결과 문서에 측정값, 정한 막대 폭·글자 크기, 시험하지 못한 것을 나눠 적는다.

**통과 기준**
| 항목 | 기준 |
|---|---|
| 판독 | 기본 막대 폭으로 20장 모두 **첫 스캔에** 정확히 읽힘 |
| 모양 | 잘림·겹침 없음. 사용자와 현장 직원이 위치·상품·수량을 바로 구분함 |
| 속도 | 측정값 확보(합격선 없음, 대수 계산용) |

판독이 기준에 못 미치면 막대 폭 → 바코드 높이 → 프린터 농도 순으로 바꿔 다시 시험하고, 통과하기 전에는 2단계로 넘어가지 않는다.

---

## 되돌리기
새 폴더와 `.gitignore` 한 줄뿐이라 폴더를 지우면 원래대로 돌아간다. 운영 프로그램·DB·배포본에는 영향이 없다.

## 시작 전에 필요한 것
1. A4 8칸의 줄 높이 네 개를 mm 단위로 실측(현재 약 8·7·7·8cm).
2. 이 PC에 `pywin32` 설치 승인.
3. 작업 6에 쓸 90×60 라벨지 약 150장, 나머지 용지는 종류별 5장, 업무용 스캐너.
