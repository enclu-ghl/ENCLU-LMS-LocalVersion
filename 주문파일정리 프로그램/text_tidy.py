"""단순 텍스트 정리 (AX-20261214-01)

수동으로 받은 주문 파일의 모든 칸을 **값은 그대로, 글자(텍스트)로만** 바꿔 97-2003 워크시트(.xls)로 저장한다.
엑셀 보안 설정으로 .xls 저장이 막힌 PC가 있어 엑셀을 거치지 않고 xlwt로 직접 쓴다.

변환 규칙 (2026-12-14 사용자 확인)
- 숫자: 정수는 `.0` 없이, 지수 표기 없이, 쉼표 없이 (20261214, 1196363257, 3990)
- 날짜·시각: `YYYY-MM-DD HH:MM:SS` (초 단위 반올림), 시각 없는 날짜는 `YYYY-MM-DD`, 시각만 있으면 `HH:MM:SS`
- 글자: 그대로 (앞 작은따옴표 `'160-0023`, 앞뒤 공백 포함)
- 빈칸은 빈칸, 불리언은 TRUE/FALSE, 오류값은 오류 글자(#N/A 등)
- 수식: 마지막 계산 결과. .xlsx에 계산 결과가 없으면 수식 글자 그대로 + 경고
- 진짜 .xls/.xlsx는 모든 시트를 같은 이름·순서로, HTML 위장 .xls는 첫 번째 표, CSV는 시트 하나
"""
import csv
import datetime as _dt
import io
import os
import re
from decimal import Decimal, InvalidOperation

XLS_MAX_ROWS = 65536
XLS_MAX_COLS = 256
XLS_MAX_CELL_CHARS = 32767
XLS_MAX_SHEET_NAME = 31

CSV_ENCODINGS = ("utf-8-sig", "cp932", "shift_jis", "euc-jp", "cp949")
_BAD_FILE_CHARS = re.compile(r'[\\/:*?"<>|]')
_BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


class TextTidyError(Exception):
    """사용자에게 그대로 보여 줄 한국어 오류."""


# ──────────────────────────── 값 → 글자 ────────────────────────────
def number_text(v):
    """숫자를 원래 값 그대로의 글자로. 1.0 → '1', 3990.0 → '3990', 0.1 → '0.1', 1e20 → '100000000000000000000'."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    try:
        d = Decimal(repr(float(v)))
    except (InvalidOperation, ValueError):
        return str(v)
    if not d.is_finite():
        return str(v)
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def _round_seconds(dt):
    return (dt + _dt.timedelta(microseconds=500000)).replace(microsecond=0)


def datetime_text(dt, with_time=True):
    dt = _round_seconds(dt)
    return dt.strftime("%Y-%m-%d %H:%M:%S") if with_time else dt.strftime("%Y-%m-%d")


def time_text(t):
    base = _dt.datetime(2000, 1, 1, t.hour, t.minute, t.second, t.microsecond)
    return _round_seconds(base).strftime("%H:%M:%S")


def _format_has_time(fmt):
    """엑셀 표시 서식에 시·분·초가 있는지 (따옴표 안 글자·[색] 제외). 'mm'만으로는 월과 구분이 안 돼 h/s로 본다."""
    f = re.sub(r'"[^"]*"|\[[^\]]*\]', "", fmt or "").lower()
    return "h" in f or "s" in f


def _trim(rows):
    """끝쪽의 완전히 빈 행·열만 잘라 낸다 (중간 빈 행·열은 그대로)."""
    while rows and not any(c != "" for c in rows[-1]):
        rows.pop()
    width = 0
    for r in rows:
        for i in range(len(r) - 1, -1, -1):
            if r[i] != "":
                width = max(width, i + 1)
                break
    return [r[:width] + [""] * (width - len(r[:width])) for r in rows]


# ──────────────────────────── 파일 읽기 ────────────────────────────
def _read_xls_binary(path):
    import xlrd
    bk = xlrd.open_workbook(path)
    sheets = []
    for sh in bk.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                t, v = cell.ctype, cell.value
                if t == xlrd.XL_CELL_NUMBER:
                    s = number_text(v)
                elif t == xlrd.XL_CELL_DATE:
                    try:
                        if v < 1:          # 시각만 (엑셀 0일)
                            s = time_text(xlrd.xldate.xldate_as_datetime(v, bk.datemode).time())
                        else:
                            dt = xlrd.xldate.xldate_as_datetime(v, bk.datemode)
                            s = datetime_text(dt, with_time=(v != int(v)))
                    except Exception:
                        s = number_text(v)   # 날짜로 못 바꾸는 값은 숫자 그대로
                elif t == xlrd.XL_CELL_BOOLEAN:
                    s = "TRUE" if v else "FALSE"
                elif t == xlrd.XL_CELL_ERROR:
                    s = xlrd.error_text_from_code.get(v, "#ERR")
                elif t in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    s = ""
                else:
                    s = str(v)
                row.append(s)
            rows.append(row)
        sheets.append((sh.name, _trim(rows)))
    return sheets, []


def _read_xlsx(path):
    import openpyxl
    wb_v = openpyxl.load_workbook(path, data_only=True)     # 계산 결과
    wb_f = openpyxl.load_workbook(path, data_only=False)    # 수식 확인용
    warnings = []
    sheets = []
    for ws_v, ws_f in zip(wb_v.worksheets, wb_f.worksheets):
        rows = []
        no_cache = 0
        for r_v, r_f in zip(ws_v.iter_rows(), ws_f.iter_rows()):
            row = []
            for cv, cf in zip(r_v, r_f):
                v = cv.value
                if v is None and cf.data_type == "f":
                    s = str(cf.value)          # 계산 결과가 저장돼 있지 않은 수식
                    no_cache += 1
                elif v is None:
                    s = ""
                elif isinstance(v, bool):
                    s = "TRUE" if v else "FALSE"
                elif isinstance(v, _dt.datetime):
                    s = datetime_text(v, with_time=_format_has_time(cv.number_format) or v.time() != _dt.time(0))
                elif isinstance(v, _dt.date):
                    s = v.strftime("%Y-%m-%d")
                elif isinstance(v, _dt.time):
                    s = time_text(v)
                elif isinstance(v, _dt.timedelta):
                    total = int(round(v.total_seconds()))
                    s = f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"
                elif isinstance(v, (int, float)):
                    s = number_text(v)
                else:
                    s = str(v)
                row.append(s)
            rows.append(row)
        if no_cache:
            warnings.append(f"'{ws_v.title}' 시트: 계산 결과가 저장되지 않은 수식 {no_cache}칸은 수식 글자 그대로 넣었습니다.")
        sheets.append((ws_v.title, _trim(rows)))
    return sheets, warnings


def _read_html(path):
    from bs4 import BeautifulSoup
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        soup = BeautifulSoup(f.read(), "lxml")
    tables = soup.find_all("table")
    if not tables:
        raise TextTidyError("HTML 형식 파일에서 표를 찾지 못했습니다.")
    warnings = []
    if len(tables) > 1:
        warnings.append(f"파일 안에 표가 {len(tables)}개 있어 첫 번째 표만 정리했습니다.")
    rows = []
    for tr in tables[0].find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if cells:
            rows.append([_html_cell_text(c) for c in cells])
    return [(_sheet_name_from_file(path), _trim(rows))], warnings


def _decode_score(text):
    """해독 결과가 사람이 쓴 글자처럼 보이는 정도. 한글(cp949) 바이트를 cp932로 읽으면 오류 없이
    반각 가타카나·사용자 정의 영역 글자로 깨진다(Codex 검토 AX-20261214-01 지적, 재현 확인) → 감점."""
    score = 0
    for ch in text:
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3:
            # 자주 쓰는 표준 2,350자(EUC-KR 2바이트)만 가점. 파이썬 euc_kr은 나머지 음절을 8바이트 조합형으로도
            # 인코딩하므로 길이로 구분한다. 확장 음절(긡·긚 등)은 일본어 바이트를 cp949로 읽을 때 주로 나옴 → 감점
            score += 2 if len(ch.encode("euc_kr", errors="ignore")) == 2 else -3
        elif 0x3040 <= o <= 0x30FF:
            score += 2                   # 히라가나·가타카나
        elif 0x4E00 <= o <= 0x9FFF:
            score += 1                   # 한자 — 한글 바이트를 euc-jp로 읽어도 한자가 되므로 낮게
        elif 0xE000 <= o <= 0xF8FF or o == 0xFFFD:
            score -= 3                   # 사용자 정의 영역·대체 문자
    return score


def decode_csv_bytes(raw):
    """utf-8이면 그대로(오판 가능성 거의 없음). 아니면 cp932·shift_jis·euc-jp·cp949 중
    오류 없이 읽히는 것들을 모두 해 보고 가장 자연스러운 글자가 되는 쪽을 고른다(같으면 앞 순서 = 일본어 우선)."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    best = None
    for enc in CSV_ENCODINGS[1:]:
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        score = _decode_score(text)
        if best is None or score > best[0]:
            best = (score, text)
    if best is None:
        raise TextTidyError("CSV 글자 인코딩을 알 수 없습니다 (utf-8 / cp932 / shift_jis / euc-jp / cp949 모두 실패).")
    return best[1]


def _html_cell_text(cell):
    """HTML 소스의 줄바꿈·들여쓰기 같은 일반 공백은 화면에 안 보이는 서식이라 양끝만 걷어 내고,
    &nbsp;·전각 공백처럼 직접 넣은 공백은 값으로 보존한다(Codex 검토 지적 부분 수용).
    &nbsp;만 들어 있는 칸(WMS 빈칸 채움)은 빈칸으로."""
    s = cell.get_text().strip(" \t\r\n\f")
    return "" if s.strip() == "" else s


def _read_csv(path):
    with open(path, "rb") as f:
        raw = f.read()
    text = decode_csv_bytes(raw)
    rows = [list(r) for r in csv.reader(io.StringIO(text, newline=""))]
    return [(_sheet_name_from_file(path), _trim(rows))], []


def _sheet_name_from_file(path):
    name = _BAD_SHEET_CHARS.sub("_", os.path.splitext(os.path.basename(path))[0]).strip("'") or "Sheet1"
    return name[:XLS_MAX_SHEET_NAME]


def read_as_text(path):
    """파일을 읽어 [(시트 이름, [[글자, ...], ...]), ...]와 경고 목록을 돌려준다."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        with open(path, "rb") as f:
            head = f.read(512).lstrip()
        if head.startswith(b"<"):
            return _read_html(path)
        return _read_xls_binary(path)
    if ext in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if ext == ".csv":
        return _read_csv(path)
    raise TextTidyError(f"지원하지 않는 파일 형식입니다: {ext or '(확장자 없음)'}\n(.xls / .xlsx / .csv 만 가능)")


# ──────────────────────────── 검사 · 저장 ────────────────────────────
def check_xls_limits(sheets):
    """97-2003(.xls) 한계를 넘는 곳 목록. 비어 있으면 저장 가능."""
    problems = []
    for name, rows in sheets:
        if len(name) > XLS_MAX_SHEET_NAME:
            problems.append(f"시트 이름이 {XLS_MAX_SHEET_NAME}자를 넘습니다: '{name}'")
        if len(rows) > XLS_MAX_ROWS:
            problems.append(f"'{name}' 시트: {len(rows):,}행 — .xls는 최대 {XLS_MAX_ROWS:,}행")
        width = max((len(r) for r in rows), default=0)
        if width > XLS_MAX_COLS:
            problems.append(f"'{name}' 시트: {width}열 — .xls는 최대 {XLS_MAX_COLS}열")
        long_cells = [(r, c) for r, row in enumerate(rows) for c, v in enumerate(row) if len(v) > XLS_MAX_CELL_CHARS]
        if long_cells:
            r, c = long_cells[0]
            problems.append(f"'{name}' 시트: 한 칸 글자 수가 {XLS_MAX_CELL_CHARS:,}자를 넘는 칸 {len(long_cells)}개 (처음: {r + 1}행 {c + 1}열)")
    return problems


def output_filename(brand, when=None):
    """YYMMDD_브랜드명_수동파일.xls (브랜드 이름에 파일 이름으로 못 쓰는 글자는 _로)."""
    when = when or _dt.datetime.now()
    safe = _BAD_FILE_CHARS.sub("_", brand).strip().rstrip(".") or "브랜드"
    return f"{when:%y%m%d}_{safe}_수동파일.xls"


def _write_xls(sheets, path):
    import xlwt
    wb = xlwt.Workbook(encoding="utf-8")
    text_style = xlwt.easyxf(num_format_str="@")
    for name, rows in sheets:
        ws = wb.add_sheet(name, cell_overwrite_ok=True)
        width = max((len(r) for r in rows), default=0)
        for c in range(width):          # 빈 칸에 나중에 입력해도 글자로 들어가게 열 서식도 텍스트로
            ws.col(c).set_style(text_style)
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                if v != "":
                    ws.write(r, c, v, text_style)
    wb.save(path)


def _read_back(path):
    """저장한 .xls를 다시 읽어 (시트 이름, 행 목록)과 '글자가 아닌 칸' 수를 돌려준다."""
    import xlrd
    bk = xlrd.open_workbook(path)
    out, non_text = [], 0
    for sh in bk.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append("")
                else:
                    if cell.ctype != xlrd.XL_CELL_TEXT:
                        non_text += 1
                    row.append(str(cell.value))
            rows.append(row)
        out.append((sh.name, _trim(rows)))
    return out, non_text


def save_xls_verified(sheets, out_path):
    """임시 파일에 저장 → 다시 읽어 모든 칸 비교 → 같을 때만 최종 이름으로 교체.
    실패하면 임시 파일을 지우고 기존 파일은 그대로 둔다."""
    folder = os.path.dirname(os.path.abspath(out_path))
    tmp = os.path.join(folder, f".~tidy_{os.getpid()}_{os.path.basename(out_path)}")
    try:
        _write_xls(sheets, tmp)
        back, non_text = _read_back(tmp)
        expected = [(n, _trim([list(r) for r in rows])) for n, rows in sheets]
        if non_text or back != expected:
            raise TextTidyError("저장한 파일을 다시 읽어 보니 원본 값과 다릅니다. 파일을 저장하지 않았습니다.")
        try:
            os.replace(tmp, out_path)
        except PermissionError:
            raise TextTidyError(f"'{os.path.basename(out_path)}' 파일이 다른 프로그램(엑셀 등)에서 열려 있어 바꿀 수 없습니다.\n"
                                "파일을 닫고 다시 실행해 주세요. (기존 파일은 그대로입니다)")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    cells = sum(1 for _, rows in sheets for row in rows for v in row if v != "")
    return {"sheets": len(sheets), "rows": sum(len(rows) for _, rows in sheets), "cells": cells}


def same_file(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
