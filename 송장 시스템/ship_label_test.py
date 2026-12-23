"""라벨 시험 도구 (AX-20261029-01 1단계). 가짜 데이터만 쓰고 DB·허브에 연결하지 않는다.

  py -3 ship_label_test.py printers
  py -3 ship_label_test.py preview --format 90x60 --items 8 --long --reprint 2
  py -3 ship_label_test.py print --printer "송장" --count 5 --items 3 --yes
  py -3 ship_label_test.py scan --count 20 --dots 3
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from ship_items import SORTS, prepare_items
from ship_model import fake_label, is_valid_tracking
from ship_print import PrintError, check_fits, list_printers, open_info, send
from ship_render import FORMATS, compose, mm_px, paginate, render

OUT = Path(__file__).resolve().parent / "out"
MAX_SHEETS = 300


def judge_scan(raw: str, expected: set[str]) -> str:
    text = raw.strip()
    if text in expected:
        return "정상"
    if is_valid_tracking(text):
        return "다른 번호"
    if re.fullmatch(r"[kㅏ][0-9]{13}", text):                # 한글 입력 상태에서 K → ㅏ
        return "한/영 확인"
    return "형식 오류"


def _save_csv(kind: str, header: list[str], rows: list[list]) -> Path:
    OUT.mkdir(exist_ok=True)
    path = OUT / f"{kind}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([header, *rows])
    return path


def _sheet_count(args, dpi: int) -> int:
    fmt = FORMATS[args.format]
    cells = args.count * len(paginate(fake_label(args.items, long_names=args.long), dpi, fmt))
    return -(-cells // (fmt.cols * len(fmt.row_mm)))


def cmd_printers(args) -> None:
    fmt = FORMATS[args.format]
    for name in list_printers():
        try:
            i = open_info(name, fmt.paper_mm)
            print(f"{name}: {i.dpi}dpi, {fmt.key} 지정 시 인쇄 영역 "
                  f"{i.printable_px[0]}×{i.printable_px[1]}점, 못 찍는 왼쪽·위 {i.offset_px[0]}·{i.offset_px[1]}점")
        except PrintError as e:
            print(f"{name}: {e}")


def cmd_preview(args) -> None:
    fmt = FORMATS[args.format]
    OUT.mkdir(exist_ok=True)
    data = fake_label(args.items, 1, 1, args.reprint, args.long)
    if args.sort:
        data = replace(data, items=prepare_items(data.items, args.sort))
    for i, img in enumerate(compose(render(data, args.dpi, fmt, args.dots), args.dpi, fmt), 1):
        path = OUT / (f"{fmt.key}_{args.dpi}dpi_{args.items}줄{'_긴이름' if args.long else ''}"
                      f"{f'_재출력{args.reprint}' if args.reprint else ''}{f'_{args.sort}' if args.sort else ''}_{i}.png")
        img.save(path, dpi=(args.dpi, args.dpi))
        print(path)


def cmd_print(args, parser) -> None:
    fmt = FORMATS[args.format]
    if not 1 <= args.count <= MAX_SHEETS:
        parser.error(f"--count는 1~{MAX_SHEETS} 사이여야 합니다.")
    sheets = _sheet_count(args, 203)
    if sheets > MAX_SHEETS:
        parser.error(f"{sheets}장이 나옵니다. 한 번에 {MAX_SHEETS}장까지만 뽑습니다.")
    print(f"프린터 '{args.printer}' · 용지 {fmt.key} · 라벨 {args.count}건 · 약 {sheets}장")
    if not args.yes:
        print("출력하지 않았습니다. 실제로 뽑으려면 --yes를 붙이세요.")
        return
    info = open_info(args.printer, fmt.paper_mm)
    check_fits(info, (mm_px(fmt.paper_mm[0], info.dpi), mm_px(fmt.paper_mm[1], info.dpi)),
               mm_px(fmt.margin_mm, info.dpi))
    cells = (img for seq in range(1, args.count + 1)
             for img in render(fake_label(args.items, seq, args.count, args.reprint, args.long),
                               info.dpi, fmt, args.dots))
    start = time.perf_counter()
    sent = send(args.printer, compose(cells, info.dpi, fmt), "송장 라벨 시험", fmt.paper_mm)
    sent_sec = time.perf_counter() - start
    print(f"프린터로 보냄: {sent}장, {sent_sec:.1f}초")
    input("마지막 장이 다 나온 순간 Enter를 누르세요: ")
    sec = time.perf_counter() - start
    print(f"실제 {sec:.1f}초 · 시간당 약 {sent / sec * 3600:,.0f}장")
    print("기록:", _save_csv("print", ["프린터", "용지", "dpi", "막대폭", "상품줄", "장수", "보낸초", "실제초",
                                    "시간당장수"],
                           [[args.printer, fmt.key, info.dpi, args.dots or "기본", args.items, sent,
                             round(sent_sec, 1), round(sec, 1), round(sent / sec * 3600)]]))


def scan_plan(args) -> list[tuple[str, int, int]]:
    """출력했을 라벨을 나온 순서대로 (송장번호, 몇 번째 장, 전체 장수)."""
    pages = len(paginate(fake_label(args.items, long_names=args.long), args.dpi, FORMATS[args.format]))
    return [(f"K{seq:013d}", page, pages) for seq in range(1, args.count + 1) for page in range(1, pages + 1)]


def scan_session(plan, read) -> list[list]:
    """라벨을 한 장씩 안내해 [번호, 장, 판정, 몇 번 만에, 잘못 읽힌 값, 시각]을 돌려준다.

    여러 장짜리 송장은 모든 장의 번호가 같으므로, 번호가 아니라 장마다 판정한다.
    """
    rows, quit_ = [], False
    for n, (no, page, pages) in enumerate(plan, 1):
        wrong: list[str] = []
        result = "안 함" if quit_ else ""
        while not result:
            raw = read(f"[{n}/{len(plan)}] {no} {page}/{pages}장: ")
            if raw.strip().lower() == "q":
                quit_, result = True, "안 함"
            elif not raw.strip():
                result = "못 읽음"
            elif judge_scan(raw, {no}) == "정상":
                result = "정상"
            else:
                wrong.append(raw.strip())
                print("  ", judge_scan(raw, {no}), "→ 같은 라벨을 다시 스캔하세요")
        tries = 0 if result == "안 함" else len(wrong) + 1
        rows.append([no, f"{page}/{pages}", result, tries, " | ".join(wrong),
                     datetime.now().isoformat("T", "seconds")])
    return rows


def cmd_scan(args) -> None:
    def read(prompt: str) -> str:
        try:
            return input(prompt)
        except EOFError:
            return "q"
    plan = scan_plan(args)
    print(f"라벨 {len(plan)}장을 안내하는 순서대로 한 장씩 스캔하세요. "
          "안 읽히면 그냥 Enter, 그만하려면 q를 입력하세요.")
    print("스캐너가 한 번에 반응하지 않아 여러 번 당겼다면 화면에는 안 잡히므로 따로 적어 주세요.")
    rows = scan_session(plan, read)
    first = sum(r[2] == "정상" and r[3] == 1 for r in rows)
    print(f"첫 스캔에 읽힘 {first}/{len(plan)} · 다시 스캔해 읽힘 {sum(r[2] == '정상' for r in rows) - first}"
          f" · 못 읽음 {sum(r[2] == '못 읽음' for r in rows)} · 안 함 {sum(r[2] == '안 함' for r in rows)}")
    print("기록:", _save_csv("scan", ["송장번호", "장", "판정", "몇번만에", "잘못읽힌값", "시각", "용지", "막대폭"],
                           [[*r, args.format, args.dots or "기본"] for r in rows]))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="송장 라벨 시험 도구 (가짜 데이터)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for cmd in ("printers", "preview", "print", "scan"):
        p = sub.add_parser(cmd)
        p.add_argument("--format", choices=FORMATS, default="90x60")
        if cmd != "printers":
            p.add_argument("--items", type=int, choices=range(1, 32), metavar="1~31", default=3)
            p.add_argument("--long", action="store_true", help="긴 상품명")
        if cmd in ("preview", "print"):
            p.add_argument("--reprint", type=int, default=0)
        if cmd == "preview":
            p.add_argument("--sort", choices=SORTS, help="같은 상품을 합치고 정렬")
        if cmd in ("preview", "scan"):
            p.add_argument("--dpi", type=int, choices=(203, 300), default=203, help="TSC는 300")
        if cmd in ("print", "scan"):
            p.add_argument("--count", type=int, default=20 if cmd == "scan" else 1)
        if cmd != "printers":
            p.add_argument("--dots", type=int, choices=(2, 3, 4), help="바코드 가장 가는 막대 폭(점)")
        if cmd == "print":
            p.add_argument("--printer", required=True)
            p.add_argument("--yes", action="store_true", help="실제로 출력")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "print":
            cmd_print(args, parser)
        else:
            {"printers": cmd_printers, "preview": cmd_preview, "scan": cmd_scan}[args.cmd](args)
    except (PrintError, ValueError) as e:
        sys.exit(f"[출력 오류] {e}")


if __name__ == "__main__":
    main()