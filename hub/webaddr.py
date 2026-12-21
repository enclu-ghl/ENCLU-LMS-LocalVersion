"""웹앱(재고조사·UPH 현황판 등) 주소 찾기 — 공개 저장소라 소스에 사내 주소를 두지 않는다 (감사 F5, AX-20261221-01).

찾는 순서
1. 환경변수 ENCLU_WEB_BASE_URL
2. config.json 의 web_base_url (허브 설정 창에서 입력)
3. 이 PC에 저장된 DB 접속정보의 서버 주소 — 웹앱과 DB가 같은 서버 PC에 있어서, 사내망·Tailscale 어느 쪽이든 맞는 주소가 된다
모두 없으면 빈 문자열을 돌려주고, 허브가 한 번 물어 config.json 에 저장한다.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

PORT = 8501
_TAILNET = ipaddress.ip_network("100.64.0.0/10")


def normalize(text) -> str:
    """사람이 적은 주소를 'http://서버:포트' 로. 'server-pc' 처럼 이름만 적어도 된다. 못 쓰는 값이면 ''."""
    text = (text or "").strip()
    if not text or any(c.isspace() for c in text):
        return ""
    typed_scheme = "://" in text
    try:
        parts = urlsplit(text if typed_scheme else f"http://{text}")
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not host:
        return ""
    if port is None and not typed_scheme:
        port = PORT
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "") + parts.path.rstrip("/")


def _is_internal(host: str) -> bool:
    """사내망·Tailscale·이 PC 주소만. 예전 클라우드 DB 주소가 남아 있어도 그쪽으로 열지 않는다."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.lower().endswith((".ts.net", ".local"))
    return ip.is_private or (ip.version == 4 and ip in _TAILNET)


def _db_hosts(values):
    try:
        yield urlsplit(values.get("DATABASE_URL") or "").hostname or ""
    except ValueError:
        pass
    yield (values.get("DB_HOST") or "").strip()


def _is_this_pc(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _web_runs_here() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def resolve(cfg: dict, creds: dict, env, web_runs_here=_web_runs_here) -> str:
    """웹앱 기본 주소. 모르면 ''.

    DB가 이 PC(localhost)면 웹앱도 실제로 떠 있을 때만 쓴다 — 연습용 DB만 있는 개발 PC에서 빈 주소를 열지 않게.
    """
    for value in (env.get("ENCLU_WEB_BASE_URL"), cfg.get("web_base_url")):
        base = normalize(value)
        if base:
            return base
    for source in (creds, env):
        for host in _db_hosts(source):
            if _is_internal(host) and (not _is_this_pc(host) or web_runs_here()):
                return f"http://{host}:{PORT}"
    return ""