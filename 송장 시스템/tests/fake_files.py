"""시험용 가짜 KSE·이지어드민 파일. 실제 번호·브랜드·개인정보를 쓰지 않는다."""
from openpyxl import Workbook

KSE_HEADER = ["", "마켓", "접수번호", "주문번호", "장바구니번호", "문의", "통관이슈-확인필요", "통관이슈-수정검토필요",
              "배송타입", "상태", "API별칭", "CS", "상품코드", "판매자코드", "상품명(Market)", "옵션코드", "수량",
              "상품명(Pick&Packing)", "받는사람", "받는사람전화", "주소", "RegionName", "item type"]
ORDER_HEADER = ["배송상태", "주문번호", "장바구니번호", "택배사", "상품명", "수량", "수취인명", "주소", "규격번호",
                "관리번호", "규격번호"]
FAKE_PERSON = "비밀이름"


def kse_row(n, tracking="K0000000000001", order="0000000001", cart="000000001", pack="[A-01] 가짜 크림(1)",
            codes="C1", alias="샘플브랜드", kind="main", **over):
    row = dict.fromkeys(KSE_HEADER, "")
    row.update({"": str(n), "마켓": "gift" if kind == "gift" else "샘플마켓", "접수번호": tracking, "주문번호": order,
                "장바구니번호": cart, "배송타입": "KSE Light", "상태": "입고대기",
                "API별칭": "" if kind == "gift" else alias, "옵션코드": codes, "수량": "1",
                "상품명(Pick&Packing)": pack, "받는사람": FAKE_PERSON, "받는사람전화": FAKE_PERSON, "주소": FAKE_PERSON,
                "RegionName": "East Japan", "item type": kind})
    row.update(over)
    return [row[h] for h in KSE_HEADER]


def order_row(order="0000000001", cart="000000001", carrier="KSE Light", mgmt="0000001"):
    return ["발주확인", order, cart, carrier, "가짜", "1", FAKE_PERSON, FAKE_PERSON, "", mgmt, ""]


def save_xlsx(path, header, rows):
    wb = Workbook()
    ws = wb.active
    for r in [header, *rows]:
        ws.append(r)
    wb.save(path)
    return str(path)


def save_html_xls(path, header, rows):
    cells = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in [header, *rows])
    with open(path, "w", encoding="utf-8") as f:
        f.write(f'<html><meta charset="utf-8"><body><table>{cells}</table></body></html>')
    return str(path)
