# 개발 PC 셋업 (서버 PC · 노트북 · 데스크탑)

개발은 세 대에서 한다. 세 대 모두 **같은 개발 환경**을 갖추고, 코드와 문서는 **GitHub로만** 맞춘다.
직원용 프로그램 설치 방법은 `새_PC_설치_가이드.md`를 본다. 이 문서는 개발 환경만 다룬다.

| PC | 역할 | 운영 DB | UPH 제어판·watchdog |
|---|---|---|---|
| 회사 서버 PC | 운영 + 개발 | **있음(실제 운영 데이터)** | 여기서만 실행 |
| 노트북 | 개발 | 자기 로컬 DB(서버 백업 사본) | 실행 금지 |
| 데스크탑(구매 예정) | 개발 | 자기 로컬 DB(서버 백업 사본) | 실행 금지 |

- 노트북·데스크탑에서 UPH 제어판이나 watchdog을 돌리면, 같은 WMS 파일이 중복 반영되거나 슬랙 알림이 섞일 수 있다.
  그래서 셋업 스크립트는 개발 PC의 슬랙 웹훅을 비워 둔다.
- 운영 데이터를 고치는 작업은 서버 PC에서 한다. 정정, 마이그레이션, 마감 시각 수정 같은 것이다.
  다른 PC의 DB는 연습용 사본이다.

---

## 1. 처음 한 번 (새 PC)

### 1-1. 직접 설치할 것
1. **Claude 데스크톱 앱**을 설치하고 로그인한다. Code 탭을 쓴다.
2. **PostgreSQL 16 이상**을 https://www.postgresql.org/download/windows/ 에서 받아 설치한다.
   - 포트는 5432로 둔다.
   - 설치 중에 `postgres` 관리자 비밀번호를 정한다. 셋업 스크립트가 한 번 물어보니 기억해 둔다.
3. PowerShell에서 Git과 GitHub CLI를 설치한다.
   ```powershell
   winget install --id Git.Git -e
   ```
   ```powershell
   winget install --id GitHub.cli -e
   ```
4. PowerShell을 새로 연 다음 GitHub에 로그인하고 git 사용자를 설정한다.
   ```powershell
   gh auth login
   ```
   ```powershell
   gh auth setup-git
   ```
   ```powershell
   git config --global user.name "enclu-ghl"
   ```
   ```powershell
   git config --global user.email "<GitHub 계정 이메일>"
   ```

### 1-2. 저장소 받기
서버 PC와 같은 위치를 권장한다. 바탕화면의 `개발 진행 중인 물류 프로그램` 폴더다.
```powershell
gh repo clone enclu-ghl/ENCLU-LMS-LocalVersion "$HOME\Desktop\개발 진행 중인 물류 프로그램\통합시스템_로컬DB"
```
웹 저장소(`웹으로 진행 중인 건/`)는 셋업 스크립트가 메인 저장소 안에 자동으로 받는다.

### 1-3. 셋업 스크립트 실행
저장소 폴더에서 실행한다.
```powershell
powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1 -Install
```
스크립트가 하는 일:

| 단계 | 내용 |
|---|---|
| 1. 도구 | Git·GitHub CLI·Python 3.14·Node.js·Codex CLI를 확인한다. `-Install`을 주면 빠진 것을 winget/npm으로 설치한다. PostgreSQL 16 이상과 서비스가 있는지도 본다. |
| 2. 로그인 | git 사용자, `gh` 로그인, `codex` 로그인 상태를 확인한다. |
| 3. 저장소 | 웹 저장소(enclu-ghl/ENCLU-LMS)가 없으면 받는다. 두 저장소 모두 원격과 비교한다. |
| 4. 패키지 | `requirements.txt` 두 개를 pip으로 설치한다. |
| 5. .env | 없는 `.env` 5개를 만든다. 모두 이 PC의 로컬 DB를 가리킨다. 이미 있는 파일은 건드리지 않는다. |
| 6. DB | `enclu_app` 계정과 `enclu_scm` DB를 만든다. 관리자 비밀번호를 한 번 묻는다. `-Dump`를 주면 백업으로 채운다. |
| 7. 시험 | UPH·_local_db·웹 시험을 돌려 결과를 보여 준다. |

- 처음 실행하면 `enclu_app` 비밀번호를 정하라고 한다. 이 PC 전용이라 서버 PC와 달라도 된다.
  입력한 값은 `.env`에만 저장되고, `.env`는 git에서 제외된다.
- 끝에 **"남은 할 일"** 목록이 나온다. 처리한 뒤 다시 실행하면 된다. 여러 번 실행해도 안전하다.
- Codex 로그인이 남았다고 나오면 `codex login`을 실행한다.
  - `codex`를 못 찾으면 PowerShell을 새로 연다.
  - "스크립트를 실행할 수 없으므로"라는 오류가 나면 아래를 한 번 실행한다(노트북에서 실제로 겪음).
    ```powershell
    Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
    ```

### 1-4. DB 데이터 채우기 (서버 백업 사본)
1. 서버 PC에서 최신 백업 파일 `enclu_scm_YYYYMMDD.sql.gz`를 가져온다. 백업은 매일 자동으로 만들어진다.
   서버 PC의 `_local_db\.env`에 있는 `BACKUP_DIR` 폴더에 있다.
2. USB나 개인 저장소로 새 PC에 옮긴다.
   - **고객 주문 정보가 들어 있으므로 GitHub나 공유 폴더에는 올리지 않는다.**
3. 새 PC에서 아래처럼 실행한다.
   ```powershell
   powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1 -Dump "D:\enclu_scm_20261201.sql.gz" -SkipPip
   ```
   - 복원은 DB가 비어 있을 때만 한다. 사본을 최신으로 바꾸려면 pgAdmin이나 psql에서 `DROP DATABASE enclu_scm;`을 한 뒤 다시 실행한다.

### 1-5. Claude·Codex 사용자 환경 (자동)
에이전트 7개, 사용자 스킬, 훅·설정, 플러그인(superpowers·frontend-design·codex), 프로젝트 메모리는
비공개 저장소 **`enclu-ghl/claude-dev-env`** 로 맞춘다. 셋업 스크립트 3-1 단계가 처음 한 번 받아서 적용한다.
- 위치: `$HOME\claude-dev-env`, 스크립트: `sync.ps1` (`pull` = 받아서 적용, `push` = 올리기)
- PC마다 사용자 이름이 달라도 된다. 경로는 자동으로 바뀐다.
- 로그인 정보, 대화 기록, Codex `config.toml`(Codex 앱이 만듦)은 넣지 않는다. 노트북에서는 Claude 앱과 Codex 앱에 로그인만 하면 된다.
- 적용한 뒤에는 Claude 앱과 Codex 앱을 다시 연다.

---

## 2. 매일 (어느 PC든)
- **시작:** Claude에게 작업을 시작한다고 말한다. CLAUDE.md 규칙에 따라 두 저장소를 `git fetch`하고, 새 커밋이 있으면 알린 뒤 받는다.
  직접 하려면 아래를 실행한다.
  ```powershell
  powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1 -SkipPip -SkipTests
  ```
- **끝:** "오늘 작업 마무리"라고 말한다. 두 저장소 모두 비밀값을 점검하고, 커밋하고, push한다.
- **다른 PC로 옮기기 전에 반드시 push한다.** push하지 않고 다른 PC에서 같은 파일을 고치면 충돌이 난다.
- **자동 알림·자동 저장 (2026-12-01):** 세션을 열면 원격 새 커밋·커밋 안 된 변경을 알려 주고 '작업 시작'을 묻는다.
  안 올린 작업이 있으면 1시간에 한 번 '작업 마무리'를 알린다. 마무리를 잊으면 세션 종료 때와 매일 23:30에
  `ax\session-sync.ps1 autosave`가 자동 커밋·push한다. 비밀값·IP·엑셀 등이 있으면 커밋하지 않고 다음 세션 시작 때 알린다.
  기록: `%LOCALAPPDATA%\enclu-session-sync\autosave.log`. 23:30 예약 작업은 셋업 스크립트가 PC마다 등록한다.

## 3. PC마다 다른 것 (GitHub로 안 맞춰지는 것)
| 항목 | 위치 | 비고 |
|---|---|---|
| DB 접속정보 | 각 프로그램 폴더 `.env` | 셋업 스크립트가 로컬 DB 기준으로 만든다 |
| DB 데이터 | 로컬 PostgreSQL | 서버 백업으로 복원한다(1-4) |
| UPH 제어판 접속 코드·슬랙 웹훅 | `UPH 시스템\.env` | 개발 PC는 비워 둔다. 서버 PC 값은 공유하지 않는다 |
| Claude·Codex 에이전트·스킬·플러그인·메모리 | 사용자 폴더 | 비공개 `claude-dev-env`로 맞춘다(1-5). 작업 시작 `sync.ps1 pull`, 끝 `sync.ps1 push` |
| Claude·Codex 로그인 | 사용자 폴더 | PC마다 직접 로그인한다 |
