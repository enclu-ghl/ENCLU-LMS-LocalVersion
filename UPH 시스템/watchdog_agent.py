"""
ENCLU UPH 실시간 현황판 — 로컬 감시 에이전트 (v3)

v3 변경점 (2026-08-06):
  - watchdog 라이브러리의 파일 이벤트 감시를 걷어내고 직접 폴링 방식으로 전환.
    이벤트 방식은 감시를 담당하는 emitter 스레드가 조용히 죽어도 Observer는 살아있는 것으로
    보여서, 몇 시간씩 새 파일을 하나도 처리 안 하는 상태를 자동으로 알아챌 수 없었음.

v2 변경점 (기존 대비):
  - detected_at(파일을 감지한 시각) 의존을 제거하고,
    WMS가 실제로 내려주는 업무 일시(송장일_날짜/시간, 배송일_날짜/시간)를 정식 컬럼으로 저장.
  - '배송 보류' 헤더를 그대로 반영해 is_hold 컬럼으로 저장 (기존엔 CS 드롭다운값 중 '보류'를 썼음).
  - 이 3개 값이 바뀔 수 있으므로(특히 보류 해제) 캐시 비교 키에 is_hold 포함.

역할:
  1. 지정된 감시 폴더(WMS 배송파일 다운로드 폴더)를 주기적으로(POLL_INTERVAL_SEC) 확인
  2. 가장 최신 파일이 아직 처리 안 된 것이면 읽어서, 각 행(주문 상품 줄)의 상태를 이전 상태와 비교
     (파일 하나가 매번 전체 스냅샷이라 최신 것 하나만 처리하면 충분)
  3. 상태(발주/접수/송장/배송) 또는 CS/보류가 바뀐 행만 Supabase로 push
  4. 판매처 → 동(A/B/F) 매핑은 sales_channel_dong_mapping 테이블을 주기적으로 조회해 반영

실행 방식:
  - 개발/테스트: `python watchdog_agent.py`
  - 실제 배포: pythonw.exe로 콘솔창 없이 백그라운드 실행 (ENCLU SCM ALL SYSTEM 런처와 동일 패턴)

필요 패키지: pandas, xlrd, openpyxl, sqlalchemy, psycopg2-binary, python-dotenv, beautifulsoup4, lxml

⚠️ 반드시 migration_uph_v2.sql을 Supabase에 먼저 실행한 뒤 이 에이전트를 가동하세요.
   (order_status_log에 invoice_datetime / delivery_datetime / is_hold 컬럼이 없으면 push_to_db가 실패합니다.)
"""

import os
import sys
import io
import time
import json
import sqlite3
import logging
from datetime import date, datetime, timezone, timedelta

import pandas as pd
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from psycopg2.extras import execute_values

# ══════════════════════════════════════════════════════════════
# 설정 (.env에서 읽음)
# ══════════════════════════════════════════════════════════════
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")                     # 기존 Streamlit 앱과 동일한 Supabase 접속정보 재사용


def _default_watch_folder() -> str:
    """감시 폴더 기본값.

    통합 exe로 배포됐을 때는 **프로그램 폴더 안**에 만든다.
    예전 기본값은 C:\\ENCLU\\WMS_다운로드 였는데, 설치 위치로 안내하는
    C:\\ENCLU_SCM\\ 과 이름만 비슷한 전혀 다른 폴더라 "폴더가 안 생긴다"는
    신고가 실제로 있었다. 프로그램 옆에 있으면 찾을 일이 없다.

    단독 실행(.py)일 때는 예전 기본값을 유지한다 — 기존 운영 PC는 .env의
    UPH_WATCH_FOLDER로 경로를 지정해 쓰고 있어 어차피 영향을 받지 않는다.
    """
    try:
        from hub import paths
        if paths.IS_FROZEN:
            return os.path.join(paths.APP_DIR, "WMS_다운로드")
    except ImportError:
        pass
    return r"C:\ENCLU\WMS_다운로드"


WATCH_FOLDER = os.getenv("UPH_WATCH_FOLDER") or _default_watch_folder()  # WMS 파일이 떨어지는 폴더
CACHE_DB_PATH = os.getenv("UPH_CACHE_DB", "uph_agent_cache.sqlite3")     # 로컬 "직전 상태" 캐시
POLL_INTERVAL_SEC = int(os.getenv("UPH_POLL_INTERVAL_SEC", "10"))       # 폴더 감시 주기(초)
MAPPING_REFRESH_SEC = int(os.getenv("UPH_MAPPING_REFRESH_SEC", "300"))  # 판매처→동 매핑 갱신 주기(초)
FILE_STABLE_WAIT_SEC = 2   # 파일이 완전히 저장될 때까지 대기 (다운로드 도중 읽기 방지)
KEEP_LATEST_FILES = int(os.getenv("UPH_KEEP_LATEST_FILES", "5"))  # 감시폴더에 최신 몇 개 파일만 남기고 정리할지
READ_RETRY_MAX = int(os.getenv("UPH_READ_RETRY_MAX", "3"))  # 파일 읽기 실패 시 최대 시도 횟수(최초 포함, 폴링마다 1회)

KST = timezone(timedelta(hours=9))

# 통합 허브 exe 안에서 돌 때는 __file__이 실행할 때마다 지워지는 임시 폴더라
# 로그가 남지 않는다. UPH 제어판이 이 로그를 읽어 상태를 보여주므로 화면이 비어버린다.
# 그래서 허브가 UPH_LOG_FILE로 쓰기 가능한 경로를 지정해주면 그쪽을 쓴다.
LOG_FILE_PATH = os.getenv("UPH_LOG_FILE") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "uph_agent.log"
)

# ⚠️ 제어판이 띄울 때 stdout은 DEVNULL이고 인코딩이 cp949라, 로그 문구의 '↳'·'—' 같은 문자를
#    콘솔 핸들러가 못 써서 매 줄마다 UnicodeEncodeError 경고가 stderr로 쏟아졌다(2026-10-20 40KB).
#    파일 로그는 멀쩡했지만 진짜 오류가 묻히므로 콘솔 쪽도 UTF-8(못 쓰는 글자는 치환)로 맞춘다.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass  # stdout이 None(pythonw)이거나 재설정을 지원하지 않는 스트림

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("uph_agent")

# WMS 파일 컬럼 → 내부 표준 컬럼 매핑 (실제 WMS 다운로드 파일 헤더 그대로 사용)
COL_MGMT_NO = "관리번호"
COL_CHANNEL = "판매처"
COL_STATUS = "상태"
COL_INVOICE = "송장번호"
COL_PRODUCT_CODE = "상품코드"
COL_PRODUCT_NAME = "상품명"
COL_CS = "CS"
COL_QTY = "상품수량"

# v2 신규 컬럼 (배송일시/송장일시/보류 — WMS 다운로드 항목 설정에 추가된 헤더)
COL_HOLD = "배송 보류"
COL_INVOICE_DATE = "송장일_날짜"
COL_INVOICE_TIME = "송장일_시간"
COL_DELIVERY_DATE = "배송일_날짜"
COL_DELIVERY_TIME = "배송일_시간"

EXTRA_COLS = ["주문번호", "주문상세번호", "옵션명", "로케이션", "바코드",
              "주문일", "주문시간", "발주일", "발주시간", "송장입력일", "주문수량"]

# 취소 계열로 간주해 수량 합계에서 제외할 CS 값.
# ⚠️ app.py의 CANCELLED_CS_VALUES와 동일하게 유지해야 한다 —
#    여기서 제외한 수량과 대시보드가 필터링하는 기준이 어긋나면 숫자가 안 맞는다.
CANCELLED_CS_VALUES = {
    "취소",
    "취소(배송전+배송후)",
    "배송전 취소",
    "배송후 취소",
    "배송전 전체취소",
    "배송후 전체취소",
    "배송전 전체 취소",
    "배송후 전체 취소",
}

REQUIRED_COLS = [COL_MGMT_NO, COL_CHANNEL, COL_STATUS, COL_INVOICE,
                  COL_PRODUCT_CODE, COL_PRODUCT_NAME, COL_CS, COL_QTY,
                  COL_HOLD, COL_INVOICE_DATE, COL_INVOICE_TIME,
                  COL_DELIVERY_DATE, COL_DELIVERY_TIME]


# ══════════════════════════════════════════════════════════════
# 일시 파싱 헬퍼
# ══════════════════════════════════════════════════════════════
def parse_kst_datetime(date_val, time_val):
    """WMS의 '날짜' + '시간' 두 컬럼(문자열/NaN)을 KST 타임존 붙은 ISO 문자열로 변환.
    둘 중 하나라도 비어있으면(아직 그 단계에 도달 안 한 행) None 반환."""
    if pd.isna(date_val):
        return None
    date_str = str(date_val).strip()
    if not date_str or date_str.lower() in ("nan", "nat"):
        return None

    time_str = str(time_val).strip() if pd.notna(time_val) else ""
    if not time_str or time_str.lower() in ("nan", "nat"):
        time_str = "00:00:00"

    try:
        dt = pd.to_datetime(f"{date_str} {time_str}")
    except Exception:
        return None
    if pd.isna(dt):
        return None

    dt = dt.to_pydatetime()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.isoformat()


# ══════════════════════════════════════════════════════════════
# DB 연결 + 매핑 캐시
# ══════════════════════════════════════════════════════════════
def get_engine():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL이 .env에 설정되어 있지 않습니다.")
    return create_engine(DATABASE_URL)


class DongMappingCache:
    """sales_channel_dong_mapping을 주기적으로 조회해 메모리에 캐싱.
    WMS 파일마다 판매처명에 공백 표기가 미묘하게 다를 수 있어(예: '아리얼 쇼피(싱가폴)' vs
    '아리얼 쇼피 (싱가폴)'), 공백을 제거한 값을 매칭 키로 사용해 이런 차이를 흡수한다.
    """

    def __init__(self, engine):
        self.engine = engine
        self.mapping = {}
        self.last_refresh = 0
        self.refresh()

    @staticmethod
    def _normalize(name):
        return "".join(str(name).split())  # 모든 공백 제거

    def refresh(self):
        # 실패해도 last_refresh를 갱신해 다음 정상 주기까지 재시도를 미룬다.
        # (안 그러면 get() 호출마다, 즉 처리 중인 행 하나하나마다 즉시 재시도가
        #  걸려서 DB가 이미 느릴 때 연결 시도가 폭주해 부하를 더 키운다 — 2026-09-08 확인)
        self.last_refresh = time.time()
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(text("SELECT channel_name, dong FROM sales_channel_dong_mapping")).fetchall()
            self.mapping = {self._normalize(r.channel_name): r.dong for r in rows}
            log.info(f"판매처→동 매핑 갱신 완료 ({len(self.mapping)}건)")
        except Exception as e:
            log.error(f"매핑 갱신 실패: {e}")

    def get(self, channel_name):
        if time.time() - self.last_refresh > MAPPING_REFRESH_SEC:
            self.refresh()
        return self.mapping.get(self._normalize(channel_name))


# ══════════════════════════════════════════════════════════════
# 로컬 캐시 (직전 상태 저장 — SQLite)
# ══════════════════════════════════════════════════════════════
def init_cache_db():
    conn = sqlite3.connect(CACHE_DB_PATH, check_same_thread=False)
    # v3 캐시: 키가 (order_key, status)이고 quantity까지 비교한다.
    # v1/v2 캐시는 order_key 하나만 키로 썼는데, 한 주문상품이 '송장'과 '배송' 두 상태로
    # 동시에 존재할 수 있어서 캐시 슬롯 하나를 두고 서로 덮어쓰는 문제가 있었다.
    # DB(order_status_log)의 충돌키와 동일하게 맞춰서 이 어긋남을 없앤다.
    # 기존 order_cache 테이블은 건드리지 않는다 (롤백 시 되돌아갈 자리).
    conn.execute("""
        CREATE TABLE IF NOT EXISTS order_cache_v3 (
            order_key  TEXT NOT NULL,
            status     TEXT NOT NULL,
            cs_status  TEXT,
            is_hold    INTEGER DEFAULT 0,
            quantity   INTEGER DEFAULT 0,
            updated_at TEXT,
            PRIMARY KEY (order_key, status)
        )
    """)
    # 작은 상태값 보관(예: SKU 요약 마지막 성공일) — 재시작해도 이어서 계산하기 위함 (AX-20261204-01)
    conn.execute("CREATE TABLE IF NOT EXISTS agent_state (key TEXT PRIMARY KEY, value TEXT)")
    conn.commit()
    return conn


def load_cache_dict(conn):
    """order_cache_v3 전체를 한 번에 메모리로 읽어온다 (행마다 SQLite 왕복하는 것 방지).
    반환: {(order_key, status): (cs_status, is_hold, quantity)}"""
    cur = conn.execute("SELECT order_key, status, cs_status, is_hold, quantity FROM order_cache_v3")
    return {(r[0], r[1]): (r[2], bool(r[3]), int(r[4] or 0)) for r in cur.fetchall()}


def bulk_save_cache(conn, updates):
    """변경된 캐시 항목들을 한 번에 upsert.
    updates: [(order_key, status, cs_status, is_hold, quantity, updated_at), ...]"""
    if not updates:
        return
    conn.executemany("""
        INSERT INTO order_cache_v3 (order_key, status, cs_status, is_hold, quantity, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(order_key, status) DO UPDATE SET
            cs_status=excluded.cs_status, is_hold=excluded.is_hold,
            quantity=excluded.quantity, updated_at=excluded.updated_at
    """, updates)
    conn.commit()


# ══════════════════════════════════════════════════════════════
# 파일 읽기 + diffing + DB push
# ══════════════════════════════════════════════════════════════
def read_wms_file(filepath):
    """
    ⚠ 모든 경로에서 값을 문자열 그대로 보존한다 (dtype 자동추론 금지).
    안 그러면 pandas가 관리번호/송장번호/전화번호처럼 숫자처럼 보이는 텍스트 컬럼을
    자동으로 숫자로 인식해서 맨 앞자리 0을 통째로 날려버리는 문제가 생긴다
    (file_splitter_gui.py에서 2026-07-29에 동일한 문제를 발견 후 수정한 것과 같은 종류의 버그).
    HTML로 위장된 xls는 원래 pd.read_html을 썼는데, read_html도 내부적으로 dtype 자동추론을 해서
    안전하지 않으므로 BeautifulSoup 직접 파싱으로 전환 (2026-08-03).
    """
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".xls":
        # 이지어드민이 내려주는 '.xls'는 진짜 바이너리 엑셀이 아니라
        # HTML 표를 xls 확장자로 감싼 것일 수도, 진짜 바이너리(OLE2) 엑셀일 수도 있음.
        # 파일 앞부분을 바이너리로 살짝 열어서 실제 포맷을 판별한다.
        with open(filepath, "rb") as f:
            head = f.read(512).lstrip()
        if head.startswith(b"<"):
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()
            df = _parse_html_table_str(html)
            if df is None:
                raise ValueError("HTML로 위장된 xls 파일에서 필요한 컬럼을 가진 표를 찾지 못함")
        else:
            df = pd.read_excel(filepath, engine="xlrd", dtype=str)
    elif ext == ".xlsx":
        df = pd.read_excel(filepath, engine="openpyxl", dtype=str)
    elif ext == ".csv":
        # utf-8-sig/cp949 둘 다 실패하면 원래 원인이 안 보이는 raw UnicodeDecodeError가
        # 그대로 새서 로그에 "byte 0x.. in position .." 같은 알아보기 힘든 메시지만 남았다
        # (file_splitter_gui.py에서 같은 문제를 먼저 발견해 고친 것과 동일한 패턴).
        last_err = None
        for enc in ("utf-8-sig", "cp949"):
            try:
                df = pd.read_csv(filepath, encoding=enc, dtype=str)
                break
            except UnicodeDecodeError as e:
                last_err = e
        else:
            raise ValueError(
                f"CSV 인코딩을 판별하지 못했습니다: {os.path.basename(filepath)}\n"
                f"(utf-8 / cp949 모두 실패)\n{last_err}"
            )
    else:
        raise ValueError(f"지원하지 않는 파일 형식: {ext}")

    df.columns = df.columns.astype(str).str.strip()
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"필수 컬럼 누락: {missing}")
    return df


def _parse_html_table_str(html_content):
    """BeautifulSoup으로 직접 파싱 — pd.read_html과 달리 dtype 자동추론을 전혀 안 해서
    숫자처럼 보이는 텍스트(관리번호, 송장번호, 전화번호 등)의 앞자리 0이 안전하게 보존된다.
    REQUIRED_COLS를 전부 포함하는 첫 번째 표를 찾아서 반환. 못 찾으면 None."""
    soup = BeautifulSoup(html_content, "lxml")
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        headers = [td.get_text(strip=True) for td in rows[0].find_all(["td", "th"])]
        if not all(c in headers for c in REQUIRED_COLS):
            continue
        data = []
        for r in rows[1:]:
            cells = [td.get_text(strip=True) for td in r.find_all("td")]
            if cells:
                data.append(cells)
        df = pd.DataFrame(data, columns=headers[:len(data[0])] if data else headers)
        # 빈 셀이 ""(빈 문자열)로 들어오는데, 다른 읽기 경로(read_excel/read_csv)는 빈 셀을
        # 실제 NaN으로 주기 때문에 pd.notna() 판정이 서로 다르게 동작하지 않도록 맞춰준다.
        df = df.replace("", pd.NA)
        return df
    return None


def merge_duplicate_rows(df, dong_cache):
    """같은 (order_key, status)로 중복되는 행들을 하나로 병합한다.

    WMS의 'UPH현황' 다운로드에는 행을 유일하게 식별하는 컬럼이 없다. 부분취소·부분교환이
    섞인 주문은 관리번호·상품코드·주문상세번호·송장번호가 전부 같은 줄이 수량과 CS만
    다르게 여러 개 내려온다. 실제 확인된 예:

        관리번호=1808854 상품코드=01345 주문상세번호=415421798 수량=1 CS=정상
        관리번호=1808854 상품코드=01345 주문상세번호=415421798 수량=3 CS=정상
        관리번호=1808854 상품코드=01345 주문상세번호=415421798 수량=2 CS=배송전 부분 취소

    이걸 그대로 두면 두 가지 문제가 생긴다 (2026-08-09 추적으로 확인):
      1. 캐시가 매 회차 서로 덮어써서 diffing이 영원히 안정되지 않고, 같은 행이 3분마다
         무한히 재푸시된다.
      2. DB는 (order_key, status)로 UPSERT하므로 여러 줄이 1행으로 뭉개지고, quantity가
         마지막 줄 값으로 덮여 '완료 상품 수량 합계'가 실제보다 적게 나온다.

    병합 규칙:
      - quantity : 취소 계열 CS인 줄을 뺀 나머지를 합산한다. 대시보드가 취소 건을 어차피
                   집계에서 제외하므로, 여기서 미리 빼두면 수량이 실제 출고량과 맞는다.
      - 전부 취소인 그룹 : 취소 상태 그대로 1건 남긴다(수량은 취소분 합계).
                   대시보드가 필터링할 수 있게 기록 자체는 남겨야 한다.
      - is_hold  : 남은 줄 중 하나라도 보류면 True (한 줄이라도 잡혀 있으면 그 주문은 못 나감).
      - 그 외 필드: 첫 줄 값. 중복 줄 사이에서 동일하다.

    반환: {(order_key, status): row dict}
    """
    merged = {}

    for _, row in df.iterrows():
        mgmt_no = str(row[COL_MGMT_NO]).strip()
        # WMS가 같은 상품의 상품코드를 어떤 날은 '3727', 어떤 날은 '03727'처럼 앞자리 0
        # 유무를 다르게 내려주는 경우가 있어, 그대로 키에 쓰면 같은 상품이 서로 다른
        # order_key로 갈라져 상태 추적이 끊긴다 (2026-08-05 확인). 앞자리 0을 제거해 정규화한다.
        product_code = str(row[COL_PRODUCT_CODE]).strip().lstrip("0") or "0"
        order_key = f"{mgmt_no}_{product_code}"

        status = str(row[COL_STATUS]).strip()
        cs_status = str(row[COL_CS]).strip() if pd.notna(row[COL_CS]) else "정상"
        is_hold = str(row[COL_HOLD]).strip() == "보류" if pd.notna(row[COL_HOLD]) else False
        try:
            qty = int(row[COL_QTY]) if pd.notna(row[COL_QTY]) else 1
        except (TypeError, ValueError):
            qty = 1

        is_cancelled = cs_status in CANCELLED_CS_VALUES
        key = (order_key, status)
        entry = merged.get(key)

        if entry is None:
            channel_name = str(row[COL_CHANNEL]).strip()
            extra_data = {
                col: (None if pd.isna(row[col]) else str(row[col]))
                for col in EXTRA_COLS
                if col in df.columns
            }
            entry = merged[key] = {
                "order_key": order_key,
                "invoice_no": str(row[COL_INVOICE]).strip(),
                "channel_name": channel_name,
                "dong": dong_cache.get(channel_name),
                "product_name": str(row[COL_PRODUCT_NAME]).strip(),
                "quantity": 0,
                "status": status,
                "cs_status": cs_status,
                "is_hold": False,
                "invoice_datetime": parse_kst_datetime(row.get(COL_INVOICE_DATE), row.get(COL_INVOICE_TIME)),
                "delivery_datetime": parse_kst_datetime(row.get(COL_DELIVERY_DATE), row.get(COL_DELIVERY_TIME)),
                "extra_data": json.dumps(extra_data, ensure_ascii=False),
                # 병합 과정에서만 쓰는 내부 값 — DB에 넣기 전에 제거한다.
                "_live_qty": 0,
                "_cancelled_qty": 0,
                "_has_live": False,
            }

        if is_cancelled:
            entry["_cancelled_qty"] += qty
        else:
            entry["_live_qty"] += qty
            entry["is_hold"] = entry["is_hold"] or is_hold
            if not entry["_has_live"]:
                # 살아있는 줄이 처음 나오면 그 CS 값을 대표값으로 삼는다
                # (초기값이 취소였을 수 있으므로 덮어쓴다)
                entry["cs_status"] = cs_status
                entry["_has_live"] = True

    # 내부 값을 정리하고 최종 quantity를 확정한다
    for entry in merged.values():
        if entry["_has_live"]:
            entry["quantity"] = entry["_live_qty"]
        else:
            # 전부 취소된 그룹 — 기록은 남기되 대시보드가 걸러낼 수 있게 취소 CS를 유지한다
            entry["quantity"] = entry["_cancelled_qty"]
        for k in ("_live_qty", "_cancelled_qty", "_has_live"):
            del entry[k]

    return merged


def process_file(filepath, engine, cache_conn, dong_cache):
    """파일 하나를 읽어 바뀐 상태만 DB·캐시에 반영한다.

    반환값: 파일 읽기에 실패했으면 False(호출부가 다음 폴링에서 재시도), 그 외 True.
    True는 "읽기 재시도 대상이 아님"이라는 뜻이지 DB 반영 성공이 아니다 — DB 반영 실패분은
    캐시를 갱신하지 않는 기존 방식으로 다음 파일에서 다시 잡힌다. 읽은 뒤 단계의 예외는 그대로 올린다.
    """
    log.info(f"파일 처리 시작: {filepath}")
    try:
        df = read_wms_file(filepath)
    except Exception as e:
        log.error(f"파일 읽기 실패 ({filepath}): {e}")
        return False

    log.info(f"총 {len(df):,}행 로드 완료 — diffing 시작")

    # 1단계: 파일 안의 중복 행을 (order_key, status) 단위로 병합.
    # 이 단계를 거치면 한 파일에서 같은 키가 두 번 나오는 일이 없어지므로,
    # 캐시가 자기 자신과 싸우며 무한 반복되는 문제가 원천 차단된다.
    merged = merge_duplicate_rows(df, dong_cache)

    # 2단계: 직전 상태와 비교해 실제로 바뀐 것만 추린다.
    cache_dict = load_cache_dict(cache_conn)   # 전체 캐시를 한 번만 메모리로 로드
    cache_updates = []
    changed_rows_dict = {}
    now_iso = datetime.now(KST).isoformat()

    for (order_key, status), entry in merged.items():
        prev = cache_dict.get((order_key, status))
        current = (entry["cs_status"], entry["is_hold"], entry["quantity"])

        # CS / 보류 / 수량 중 하나라도 바뀐 경우에만 반영 (동일하면 스킵)
        if prev == current:
            continue

        cache_updates.append(
            (order_key, status, entry["cs_status"], int(entry["is_hold"]), entry["quantity"], now_iso)
        )

        # 실시간 현황판이 참고하는 상태는 '송장' / '배송'이 핵심.
        # 그 외 상태(발주/접수)는 캐시만 갱신하고 DB에는 올리지 않는다.
        if status not in ("송장", "배송"):
            continue

        entry["detected_at"] = now_iso
        changed_rows_dict[(order_key, status)] = entry

    changed_rows = list(changed_rows_dict.values())

    log.info(f"diffing 완료 — 캐시 변경 대상 {len(cache_updates):,}건 / DB 반영 대상(송장·배송) {len(changed_rows):,}건")

    if not changed_rows and not cache_updates:
        log.info("변경된 상태 없음 (신규 반영 대상 0건)")
        return True

    unmapped = sorted({r["channel_name"] for r in changed_rows if r["dong"] is None})
    if unmapped:
        log.warning(f"매핑 안 된 판매처 발견: {unmapped} — Streamlit '판매처 매핑 관리'에서 추가해주세요.")

    # ⚠️ DB에 먼저 반영하고, 실제로 성공한 만큼만 캐시에 반영한다.
    # 예전엔 캐시를 먼저 갱신했는데, push_to_db가 청크 중간에 실패하면 캐시는 이미
    # "반영됨"으로 적혀서 다음 폴링에서 '변경 없음'으로 오판 — 그 행들이 재시도 없이
    # 영구히 DB에 안 들어가는 사고가 있었다(2026-08-19 감사로 발견).
    pushed_keys = set()
    if changed_rows:
        succeeded_rows = push_to_db(engine, changed_rows)
        pushed_keys = {(r["order_key"], r["status"]) for r in succeeded_rows}
        if len(succeeded_rows) < len(changed_rows):
            log.error(
                f"DB 반영 일부 실패: {len(succeeded_rows):,}/{len(changed_rows):,}건만 반영됨 — "
                f"나머지 {len(changed_rows) - len(succeeded_rows):,}건은 캐시를 갱신하지 않아 "
                f"다음 폴링에서 다시 시도됩니다."
            )
        else:
            log.info(f"DB 반영 완료: {len(succeeded_rows):,}건")

    # 발주/접수처럼 애초에 DB에 안 올라가는 상태 변경은 그대로 캐시에 반영해도 안전하다.
    # 송장/배송은 실제로 DB 반영에 성공한 것만 캐시에 반영 — 실패분은 캐시를 그대로 둬서
    # 다음 폴링에서 '아직 안 바뀐 것'으로 다시 잡히게 한다.
    safe_cache_updates = [
        u for u in cache_updates
        if u[1] not in ("송장", "배송") or (u[0], u[1]) in pushed_keys
    ]
    bulk_save_cache(cache_conn, safe_cache_updates)
    skipped = len(cache_updates) - len(safe_cache_updates)
    if skipped:
        log.warning(f"DB 반영 실패로 캐시 갱신을 보류한 행: {skipped:,}건 (다음 폴링에서 재시도)")
    return True


def push_to_db(engine, rows, chunk_size=50):
    """대량 행을 psycopg2의 execute_values로 upsert.
    이러면 청크(기본 50행)당 네트워크 왕복이 '딱 1번'만 발생한다.

    ⚠️ 2026-09-01: chunk_size를 2000 -> 300으로 낮춤. UPH 검색 CS 필터를 "전체"로
    연 뒤(v1.3.17) 한 회차 변경분이 1,500~1,700건대로 커지면서, 그 전엔 1,000건대도
    순식간에 끝나던 단일 INSERT가 갑자기 140초 넘게 걸리다 statement timeout으로
    취소되는 게 3회 연속 재현됨(같은 배치가 캐시 미반영으로 계속 재시도되며 진행이
    전혀 안 됨). 원인이 단순 행 수 증가가 아니라 락 경합 등일 가능성이 있어 확실히
    규명은 못 했지만, 청크를 작게 쪼개면 (a) 각 문장이 타임아웃 안에 끝날 확률이
    높아지고 (b) 실패해도 잃는 작업량이 줄어든다.

    ⚠️ 2026-09-09: chunk_size를 300 -> 50으로 재차 낮춤. 매크로가 몇 시간 멈춰있다가
    재시작되면서 밀린 변경분이 12,000건대로 쌓였는데, 300행 청크의 '첫 청크'조차
    끝까지 못 가고 매번 timeout으로 취소돼 회차마다 진행이 전혀 안 되는 상황이
    실제로 발생함. 청크를 더 잘게 쪼개서 최소한 앞쪽 청크는 커밋되게 해 조금씩이라도
    전진하도록 함.

    반환: 실제로 커밋에 성공한 행 리스트(원본 순서 유지, 부분 리스트일 수 있음).
    청크마다 즉시 커밋하므로, 중간 청크에서 실패해도 그 앞 청크는 이미 DB에 들어간
    상태다. 호출부(process_file)가 이 반환값으로 '성공한 만큼만' 캐시에 반영해야
    캐시와 실제 DB 상태가 어긋나지 않는다 — 여기서 예외를 그대로 던지면 그 정보가
    호출부에 전달되지 않으므로, DB 오류는 여기서 잡아서 로그만 남기고 중단한다.
    """
    if not rows:
        return []

    columns = ["order_key", "invoice_no", "channel_name", "dong", "product_name",
               "quantity", "status", "cs_status", "is_hold",
               "invoice_datetime", "delivery_datetime", "detected_at", "extra_data"]
    sql = f"""
        INSERT INTO order_status_log ({', '.join(columns)})
        VALUES %s
        ON CONFLICT (order_key, status) DO UPDATE SET
            cs_status = EXCLUDED.cs_status,
            is_hold = EXCLUDED.is_hold,
            invoice_datetime = EXCLUDED.invoice_datetime,
            delivery_datetime = EXCLUDED.delivery_datetime,
            dong = EXCLUDED.dong,
            invoice_no = EXCLUDED.invoice_no,
            quantity = EXCLUDED.quantity,
            extra_data = EXCLUDED.extra_data,
            detected_at = EXCLUDED.detected_at
    """
    # invoice_datetime / delivery_datetime / detected_at / extra_data 캐스팅 명시
    template = "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)"

    total = len(rows)
    succeeded = []
    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        for i in range(0, total, chunk_size):
            chunk = rows[i:i + chunk_size]
            values = [tuple(r[c] for c in columns) for r in chunk]
            try:
                execute_values(cur, sql, values, template=template, page_size=chunk_size)
                raw_conn.commit()
            except Exception:
                log.exception(
                    f"DB 저장 실패 — {i:,}/{total:,}건 지점에서 중단. "
                    f"이 청크({len(chunk)}건)와 이후 청크는 보류됨(캐시 미반영, 다음 폴링에서 재시도)."
                )
                try:
                    raw_conn.rollback()
                except Exception:
                    pass
                break
            succeeded.extend(chunk)
            log.info(f"  ↳ DB 저장 진행: {min(i + chunk_size, total):,} / {total:,}건")
    finally:
        raw_conn.close()
    return succeeded


# ══════════════════════════════════════════════════════════════
# SKU별 일별 출고 요약 (재고보충계획용 수요 데이터)
# ══════════════════════════════════════════════════════════════
# order_status_log는 용량 관리 정책상 2개월 뒤 원본이 지워진다. 그 전에
# 상품코드(옵션명)별 하루 출고량만 미리 요약해서 sku_daily_shipment에 남겨두면,
# 원본이 사라져도 수요 예측에 쓸 이력은 계속 쌓인다.
NOT_CANCELLED_SQL_WD = "cs_status NOT IN (" + ", ".join(f"'{v}'" for v in CANCELLED_CS_VALUES) + ")"

SKU_AGG_INTERVAL_SEC = int(os.getenv("UPH_SKU_AGG_INTERVAL_SEC", "3600"))   # 1시간마다 — DB 부하 완화(2026-09-05, t4g.nano 용량 문제로 10분→1시간)
SKU_AGG_LOOKBACK_DAYS = 3   # 늦게 들어오는 배송확정 반영— 최근 며칠은 계속 다시 계산


def build_sku_daily_shipment(engine, date_from, date_to, chunk_size=2000):
    """[date_from, date_to] 구간(KST 날짜)을 상품코드별로 다시 집계해서 upsert.
    같은 구간을 몇 번 다시 돌려도 결과가 같다(멱등) — 그래서 최근 며칠을 매번
    재계산해도 안전하다.

    push_to_db와 같은 방식(execute_values 일괄 upsert)을 쓴다 — 이 함수는 watchdog
    메인 루프에서 10분마다 불리므로, 행 하나씩 왕복하면 그만큼 감시가 지연된다."""
    query = f"""
        SELECT (delivery_datetime AT TIME ZONE 'Asia/Seoul')::date AS work_date,
               COALESCE(NULLIF(extra_data->>'옵션명', ''), 'UNKNOWN') AS product_code,
               MAX(product_name) AS product_name,
               SUM(quantity) AS shipped_qty,
               COUNT(DISTINCT invoice_no) AS order_count
        FROM order_status_log
        WHERE status='배송' AND {NOT_CANCELLED_SQL_WD}
          AND delivery_datetime IS NOT NULL
          AND (delivery_datetime AT TIME ZONE 'Asia/Seoul')::date BETWEEN :d1 AND :d2
        GROUP BY 1, 2
    """
    with engine.connect() as conn:
        rows = conn.execute(text(query), {"d1": date_from, "d2": date_to}).fetchall()
    if not rows:
        return 0

    sql = """
        INSERT INTO sku_daily_shipment
            (work_date, product_code, product_name, shipped_qty, order_count, updated_at)
        VALUES %s
        ON CONFLICT (work_date, product_code) DO UPDATE SET
            product_name = EXCLUDED.product_name,
            shipped_qty  = EXCLUDED.shipped_qty,
            order_count  = EXCLUDED.order_count,
            updated_at   = now()
    """
    template = "(%s, %s, %s, %s, %s, now())"
    values = [(r.work_date, r.product_code, r.product_name or "",
               int(r.shipped_qty or 0), int(r.order_count or 0)) for r in rows]

    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        for i in range(0, len(values), chunk_size):
            execute_values(cur, sql, values[i:i + chunk_size], template=template, page_size=chunk_size)
        raw_conn.commit()
    finally:
        raw_conn.close()
    return len(rows)


SKU_AGG_MAX_CATCHUP_DAYS = 45   # 따라잡기 상한 — 원본(order_status_log) 보존 2개월 안쪽


def sku_agg_start(today, last_done):
    """요약 재계산 시작일. 평소엔 최근 SKU_AGG_LOOKBACK_DAYS일이지만, 마지막으로 요약된 날짜(last_done)가
    그보다 오래됐으면 거기서부터 다시 센다 — 주기가 재계산 범위보다 길어도 빈 날이 생기지 않게.
    (2026-12-03 실측: 주기 7일 > 범위 3일이라 11-28부터 요약이 비었다. AX-20261204-01)"""
    start = today - timedelta(days=SKU_AGG_LOOKBACK_DAYS)
    if last_done is not None:
        start = min(start, last_done - timedelta(days=SKU_AGG_LOOKBACK_DAYS))
    return max(start, today - timedelta(days=SKU_AGG_MAX_CATCHUP_DAYS))


def sku_agg_last_done(engine):
    """요약 테이블에 들어 있는 가장 최근 날짜(없으면 None). 마지막 성공일 기록이 없을 때(첫 실행·캐시 리셋)만 쓴다
    — 중간에 빈 날이 있어도 최신 행에 가려지므로 평소 기준으로는 쓰지 않는다(Codex 검토 1)."""
    with engine.connect() as conn:
        return conn.execute(text("SELECT MAX(work_date) FROM sku_daily_shipment")).scalar()


def sku_agg_last_run(cache_conn):
    """마지막으로 요약을 성공한 날짜(KST, 로컬 캐시 agent_state). 없으면 None."""
    row = cache_conn.execute("SELECT value FROM agent_state WHERE key = 'sku_agg_last_run'").fetchone()
    try:
        return date.fromisoformat(row[0]) if row and row[0] else None
    except ValueError:
        return None


def set_sku_agg_last_run(cache_conn, d):
    cache_conn.execute("INSERT INTO agent_state (key, value) VALUES ('sku_agg_last_run', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (d.isoformat(),))
    cache_conn.commit()


def cleanup_old_downloads(folder, keep_n=KEEP_LATEST_FILES, protected=()):
    """감시폴더에 WMS 다운로드 파일이 계속 쌓이는 것을 방지 — 수정시각(mtime) 기준
    최신 keep_n개만 남기고 나머지는 삭제한다. 이미 처리(diffing)까지 끝난 파일들이라
    지워도 데이터 유실은 없음 (반영 결과는 이미 DB에 저장돼 있음).
    protected: 아직 처리 안 된 파일(읽기 재시도 대기·다운로드 중) — 오래됐어도 지우지 않는다.
    그래서 일시적으로 keep_n개보다 많이 남을 수 있다."""
    try:
        files = [
            os.path.join(folder, f) for f in os.listdir(folder)
            if f.lower().endswith((".xls", ".xlsx", ".csv")) and os.path.isfile(os.path.join(folder, f))
        ]
        if len(files) <= keep_n:
            return
        files.sort(key=os.path.getmtime, reverse=True)  # 최신 파일이 앞으로 오게 정렬
        for old_file in files[keep_n:]:
            if old_file in protected:
                continue
            try:
                os.remove(old_file)
                log.info(f"오래된 다운로드 파일 정리: {os.path.basename(old_file)}")
            except Exception as e:
                log.warning(f"파일 삭제 실패({os.path.basename(old_file)}): {e}")
    except Exception as e:
        log.warning(f"다운로드 폴더 정리 중 오류: {e}")


# ══════════════════════════════════════════════════════════════
# 폴더 감시 (직접 폴링)
# ══════════════════════════════════════════════════════════════
def find_new_wms_files(folder, processed):
    """감시 폴더에서 아직 처리 안 한 WMS 파일들을 오래된 순으로 반환.

    ⚠️ 예전엔 '가장 최신 파일 하나만' 처리했다 — 다운로드 매크로가 매번 전체
    스냅샷 하나만 만들 때는 그걸로 충분했다. 그런데 매크로가 회차당 서로 다른
    기준(송장입력일/배송일)으로 파일을 2개씩 만들도록 바뀌면서(2026-08-31),
    두 파일이 서로 다른(대부분 안 겹치는) 행을 담게 됐다 — 최신 것만 처리하면
    먼저 받은 파일의 내용이 통째로 반영 안 된 채 사라지는 사고가 났을 것이다.
    그래서 '아직 처리 안 한 파일 전부'를 오래된 순으로 처리하도록 바꿨다."""
    try:
        files = [
            os.path.join(folder, f) for f in os.listdir(folder)
            if f.lower().endswith((".xls", ".xlsx", ".csv"))
            and os.path.isfile(os.path.join(folder, f))
        ]
    except OSError as e:
        log.warning(f"감시 폴더 조회 실패: {e}")
        return []
    new_files = [f for f in files if f not in processed]
    new_files.sort(key=os.path.getmtime)
    return new_files


def is_file_settled(filepath):
    """다운로드가 끝나 파일이 안정됐는지 확인 (쓰는 중인 파일을 읽지 않기 위함).
    마지막 수정 시각이 FILE_STABLE_WAIT_SEC 이상 지났으면 다 받은 것으로 본다."""
    try:
        return (time.time() - os.path.getmtime(filepath)) >= FILE_STABLE_WAIT_SEC
    except OSError:
        return False


# ══════════════════════════════════════════════════════════════
# 메인
# ══════════════════════════════════════════════════════════════
def main():
    # 감시 폴더는 없으면 만든다.
    # 예전에는 없으면 그냥 종료했는데, 통합 exe를 새 PC에 설치하면 이 폴더가 당연히
    # 없어서 UPH 제어판에서 시작을 눌러도 즉시 죽어버렸다. 폴더를 만들지 못하는
    # 경우(권한 없음 등)에만 실패로 처리한다.
    if not os.path.isdir(WATCH_FOLDER):
        try:
            os.makedirs(WATCH_FOLDER, exist_ok=True)
            log.info(f"감시 폴더를 새로 만들었습니다: {WATCH_FOLDER}")
        except OSError as e:
            log.error(
                f"감시 폴더를 만들 수 없습니다: {WATCH_FOLDER}  ({e})\n"
                f"  → 다른 위치를 쓰려면 환경변수 UPH_WATCH_FOLDER를 지정하세요."
            )
            sys.exit(1)

    engine = get_engine()
    cache_conn = init_cache_db()
    dong_cache = DongMappingCache(engine)

    log.info(f"UPH watchdog 에이전트 시작 (v3) — 감시 폴더: {WATCH_FOLDER}")

    # v3 (2026-08-06): watchdog 라이브러리의 파일 이벤트 감시를 걷어내고 직접 폴링으로 전환.
    # 이벤트 방식은 실제 감시를 담당하는 emitter 스레드가 조용히 죽어도 Observer 객체는
    # is_alive()=True를 계속 반환해서, "프로세스는 멀쩡한데 몇 시간째 새 파일을 하나도 처리
    # 안 하는" 상태를 자동으로 알아챌 수 없었다 (2026-08-06, 1~2시간씩 통째로 건너뛴 구간이
    # 반복되던 걸 로그로 확인). 그래서 이벤트 대신 주기적으로 폴더를 직접 훑는다.
    #
    # ⚠️ v3 당시엔 다운로드 매크로가 매번 전체 스냅샷 하나만 만들어서 '최신 파일 하나만'
    # 처리해도 충분했다. 2026-08-31 매크로가 회차당 서로 다른 기준(송장입력일/배송일)으로
    # 파일을 2개씩 만들도록 바뀌면서 그 전제가 깨졌다 — 두 파일이 서로 다른(대부분 안
    # 겹치는) 행을 담으므로, 최신 것만 보고 이전 걸 버리면 그 파일의 내용이 통째로
    # 반영 안 된다. 그래서 '아직 처리 안 한 파일 전부'를 오래된 순으로 처리하도록 바꿨다.
    processed_files = set()
    # 읽기 실패 파일 → 지금까지 시도 횟수. 다운로드 직후 잠금·부분 저장 같은 일시적 실패를
    # 다음 폴링에서 다시 읽기 위함. 예전엔 실패해도 processed로 넣어 재시작 전까지 영영 안 읽었다(감사 F6).
    read_failures = {}
    last_sku_agg = 0.0
    try:
        while True:
            try:
                new_files = find_new_wms_files(WATCH_FOLDER, processed_files)
                any_processed = False
                for f in new_files:
                    if not is_file_settled(f):
                        # 아직 다운로드 중일 수 있음 — 다음 폴링에서 재확인. 뒤 파일들은 수정 시각이 더 새것이라
                        # 먼저 반영하면 순서가 뒤집히므로(재시도 대기 파일 포함) 건너뛰지 않고 여기서 멈춘다.
                        break
                    if process_file(f, engine, cache_conn, dong_cache):
                        read_failures.pop(f, None)
                    else:
                        tries = read_failures.get(f, 0) + 1
                        if tries < READ_RETRY_MAX:
                            read_failures[f] = tries
                            log.warning(f"파일 읽기 실패 {tries}/{READ_RETRY_MAX}회 — 다음 폴링에서 재시도: "
                                        f"{os.path.basename(f)}")
                            # 더 새로운 파일은 이번 폴링에 처리하지 않는다. 새 파일을 먼저 반영한 뒤 이 파일을
                            # 재시도하면, 같은 주문의 CS·보류·수량이 과거 값으로 되돌아간다(upsert가 파일 시각을
                            # 보지 않음). 오래된 파일부터 순서대로 반영되도록 여기서 멈춘다.
                            break
                        read_failures.pop(f, None)
                        log.error(f"파일 읽기 {tries}회 실패 — 재시도 중단. 이 파일의 변경분은 반영되지 않았습니다: "
                                  f"{os.path.basename(f)}")
                    processed_files.add(f)
                    any_processed = True
                if any_processed:
                    # 이번 폴링에서 아직 처리 못 한 파일(재시도 대기·다운로드 중)은 지우지 않는다
                    cleanup_old_downloads(WATCH_FOLDER,
                                          protected={f for f in new_files if f not in processed_files})
            except Exception:
                log.exception("파일 처리 중 예외 발생 (감시는 계속 유지됨)")

            # SKU별 일별 출고 요약 — 재고보충계획용 수요 데이터가 계속 쌓이도록 주기적으로 재계산
            if time.time() - last_sku_agg >= SKU_AGG_INTERVAL_SEC:
                try:
                    today_kst = datetime.now(KST).date()
                    last = sku_agg_last_run(cache_conn) or sku_agg_last_done(engine)
                    d_from = sku_agg_start(today_kst, last)
                    if last is not None and last - timedelta(days=SKU_AGG_LOOKBACK_DAYS) < d_from:
                        log.warning(f"SKU 요약 따라잡기 상한({SKU_AGG_MAX_CATCHUP_DAYS}일) 초과 — "
                                    f"{last - timedelta(days=SKU_AGG_LOOKBACK_DAYS)} ~ {d_from - timedelta(days=1)}은 "
                                    f"자동 보충 안 함. 원본이 남아 있으면 웹앱 요약 보충으로 채울 것")
                    n = build_sku_daily_shipment(engine, d_from, today_kst)
                    set_sku_agg_last_run(cache_conn, today_kst)
                    log.info(f"SKU별 일별 출고 요약 갱신: {d_from} ~ {today_kst} ({n}건)")
                except Exception:
                    log.exception("SKU별 일별 출고 요약 갱신 실패 (감시는 계속 유지됨)")
                last_sku_agg = time.time()

            time.sleep(POLL_INTERVAL_SEC)
    except KeyboardInterrupt:
        log.info("에이전트 종료 요청 받음")
    cache_conn.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("치명적 오류로 에이전트가 종료됨")
        sys.exit(1)