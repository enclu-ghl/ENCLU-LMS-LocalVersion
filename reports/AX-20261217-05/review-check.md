# AX-20261217-05 review-check (Claude, 2026-12-18)

Codex 검토 `review.md`의 2건을 코드·시험으로 검증했고, 둘 다 실제 문제라 반영했다.

| # | Codex 지적 | 판정 | 조치 |
|---|---|---|---|
| 1 (높음) | 제한 매뉴얼 글을 일반 매뉴얼로 옮기면, 옮기기 전 제한 본문이 이력에서 일반 계정에 보임 | **맞음.** `revisions()`가 글의 현재 위치만 검사했음 | 이력을 판마다 "그 판이 있던 섹션의 매뉴얼" 공개 범위로 다시 거름. 섹션이 없어진 판은 제한으로 봄. 시험 `test_moved_out_of_restricted_hides_old_revisions`: 일반 계정에는 이동 후 판 1개만, 마스터에는 2개 |
| 2 (중간) | 작성자를 바꾼 이력만으로는 바뀌기 전후 작성자를 알 수 없음 | **맞음.** 이력 표에 행동한 사람(actor)만 있고 작성자가 없었음 | `manual_article_revision`에 `author_kind`·`author_account_id`·`author_name` 스냅숏 열 추가(migration.sql). `_revision()`이 방금 반영된 글 행에서 작성자를 떠 옴(INSERT … SELECT, 1행이 아니면 오류). 가져오기 v1에도 같은 열을 채움. 시험: 작성자 변경 뒤 이력이 `import→staff(계정)`로 남는지 확인 |

## 시험 (실제 실행)
- 웹 전체 `unittest discover`: 313개 통과. 켠 DB 시험 10종: AUTH, BRAND, CORRECTION, DEVBOX, INV_ARCHIVE, LEADER, MANUAL, MP, SUPPLY, WEEKLY.
- 화면 시험 실패 0: apptest_manual, apptest_auth, apptest_devbox, apptest_inventory_archive, apptest_actor.
- 시험 보완: DB 시험 4개(test_manual·test_devbox·test_leader_pg·test_weekly_logic)의 임시 표 확인을 `relnamespace = pg_my_temp_schema()`로 바꿈.
  예전 `relpersistence='t'`는 다른 연결(미리보기 서버)의 임시 표까지 세어 거짓 실패가 났음.
- 실제 원본 미리보기(쓰기 없음): 매뉴얼 5, 글 294, 누락 낱말 0, 링크 수 일치.

## 검토 뒤 Claude가 더 고친 점 (화면 미리보기에서 발견)
- 새 글 저장 뒤 보기 화면으로 갈 때, 위젯을 그리기 전에 `mn_jump`로 매뉴얼·섹션·글을 옮겨 담음.
  위젯 상태가 버려져 첫 매뉴얼로 돌아가던 문제를 고친 것.
- 검색어가 있으면 모든 매뉴얼에서 찾고, 결과 묶음 머리에 "매뉴얼 › 섹션"을 표시.
- 본문을 낱말 단위로 줄바꿈(`word-break: keep-all`). 숫자 없는 `mark`('자주 사용', '참고')는 제목 앞이 아니라 태그로.

## 실행하지 못한 것
- Codex는 실제 원본 대조·DB 적용·시험 실행을 하지 않았다고 밝힘. 이 부분은 위 Claude 실행 결과로 대신함.
- 운영 적용 기록은 아래에 이어 적는다.

## 운영 적용 기록 (12-18 16:39~, 사용자 승인 "검토 반영 운영 적용 진행")
- 백업 `pre_AX-20261217-05_20261218_1639.sql.gz` 40.0MB, COPY 표 54개, 정상 종료 표시 확인.
- `migration.sql` 적용: 새 표 5개(기존 표와 같은 소유자), 외래키 8개, 0행.
- 가져오기 `--apply` (편집자용 원본 + 직원용 대조): 새 글 294 · 매뉴얼 5 · 섹션 59. 다시 미리보기 → 새 글 0 · 이미 있음 294 (중복 없음).
  매뉴얼별 글(자주 사용): ezadmin 140(74) · jqsm 21(7) · kse 102(44) · logistics 20(6) · sysops 11(5, 제한). 가져오기 이력 294행.
- 웹앱 재시작(pid 508 → 18740), health ok, `?system=manual` 200.
- 화면: 원본 HTML 디자인(노랑 표지·왼쪽 고정 목차·검정 번호 배지·연노랑 자주 쓰는 업무)을 따라 다시 꾸밈 — 미리보기로 데스크탑·휴대폰·어두운 화면 확인.
- 되돌리기: 화면 문제면 웹 코드 이전 판 → 재시작. 표 삭제는 글·이력이 사라지므로 백업 후 migration.sql 맨 위 DROP 주석 참고.
