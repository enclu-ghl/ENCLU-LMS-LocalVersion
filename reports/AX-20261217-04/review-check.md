# AX-20261217-04 review-check (Claude, 2026-12-18)

## Codex 지적 3건 — 모두 수용, 수정함 (대상: ax/devbox.py)
1. (중간) `list`가 200건에서 말없이 잘림 → `--limit`(기본 500), 한도에 닿으면 "더 있습니다" 안내.
2. (중간) 초안 뒤 글 내용이 바뀌어도 등록됨 → 초안에 **지문**(글 제목·본문·종류·상태·공개·수정 시각 + 댓글 수·최신 id·수정·숨김) 저장,
   `post`는 글 행을 잠그고 지문을 다시 계산해 다르면 거부.
3. (중간) 커밋 후 초안 삭제 실패 → 재실행 중복 등록 → 등록하면 댓글이 하나 늘어 지문이 바뀌므로 남은 초안은 거부된다(2번과 같은 장치).
- 시험 `test_claude_script_draft_guard`: 글 수정 후 거부 / 승인 없이 거부 / 초안 삭제 실패 모의 후 재등록 거부 / Claude 대행 댓글 1건.

## 검토 범위 메모
- Codex는 루트 저장소 미추적 파일(ax/devbox.py)만 diff로 봤다. 웹 저장소(app.py 화면·devbox_logic.py)는 Claude 시험으로 확인:
  `tests/test_devbox.py` 20건(순수 7 + PG 13, `DEVBOX_PG_TEST=1`), `tests/apptest_devbox.py` 실패 0
  (표 없으면 카드 숨김·준비 중 → 직원 글쓰기 → 다른 직원 차단 → 마스터 검토·공개 → 공개 글 읽기만).

## 회귀
- 웹 전체 `unittest discover`(PG 플래그 10개) **296건 통과**, apptest_auth·apptest_actor·apptest_inventory_archive 실패 0.

## 실행하지 못한 것
- 두 연결 동시 경합(이 PC는 운영 DB뿐) → 행 잠금(FOR UPDATE)·계정 단위 advisory 잠금으로 직렬화, 순차 시험으로 대체.
- 첨부 업로드는 AppTest가 file_uploader를 못 눌러 로직 시험으로만 확인(화면 업로드는 운영 적용 후 직접 확인).

## 운영 상태
- app.py는 운영 폴더에서 바로 실행 → 이미 반영됐지만 **표가 없어 카드가 숨겨진 상태**(시험으로 확인). 운영 적용 = 백업 → migration.sql → 웹앱 재시작(새 모듈) — 사용자 승인 후.

## 운영 적용 기록 (12-18 09:15~, 사용자 승인)
- 백업 `pre_AX-20261217-04_20261218_0915.sql.gz` 39.9MB, COPY 표 51개, 정상 종료 표시 확인.
- `migration.sql` 적용: 새 표 3개(기존 표와 같은 소유자), 외래키 5개, 0행.
- 웹앱 재시작(이전 프로세스 종료 → 예약 작업 시작), health ok. `ax/devbox.py list` 정상(0건). 로그 오류는 재시작 때 끊긴 브라우저 연결뿐.
- 남은 확인(사용자): 로그인 후 허브 카드·글쓰기·첨부 업로드 한 번.
- 되돌리기: 카드가 문제면 웹 코드 이전 판 → 재시작. 표 삭제는 글·첨부가 사라지므로 백업 후 `DROP TABLE public.devbox_attachment, public.devbox_comment, public.devbox_post;`
