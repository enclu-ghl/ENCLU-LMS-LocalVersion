<#
ENCLU SCM 개발 PC 셋업 (서버 PC · 노트북 · 데스크탑 공통)

  사용법 (저장소 루트에서):
    powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1                 # 점검 + 설정
    powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1 -Install        # 빠진 도구를 winget/npm으로 설치
    powershell -ExecutionPolicy Bypass -File ax\setup-dev-pc.ps1 -Dump D:\enclu_scm_20261201.sql.gz   # 서버 백업으로 로컬 DB 채우기

  여러 번 실행해도 안전하다. 이미 있는 .env·DB·저장소는 덮어쓰지 않는다.
  비밀번호는 이 창에서 직접 입력받고 파일·화면에 출력하지 않는다(.env에만 저장, .env는 git 제외).
  안내: docs/개발PC_셋업.md
  이 파일은 한글 경로 때문에 UTF-8(BOM)으로 저장한다 — Windows PowerShell 5.1 호환.
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [string]$Dump,
    [switch]$SkipPip,
    [switch]$SkipTests
)

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding $false
$OutputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$env:PYTHONIOENCODING = 'utf-8'

$Root   = Split-Path $PSScriptRoot -Parent
$WebDir = Join-Path $Root '웹으로 진행 중인 건'
$UphDir = Join-Path $Root 'UPH 시스템'
$WebRepo = 'enclu-ghl/ENCLU-LMS'
$Issues = New-Object System.Collections.ArrayList

function Step([string]$t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Ok([string]$t)   { Write-Host "  [OK] $t" -ForegroundColor Green }
function Info([string]$t) { Write-Host "  - $t" }
function Warn([string]$t) { Write-Host "  [!!] $t" -ForegroundColor Yellow; [void]$Issues.Add($t) }
function Has([string]$c)  { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Read-Secret([string]$prompt) {
    $s = Read-Host -AsSecureString $prompt
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}

Write-Host "ENCLU SCM 개발 PC 셋업 — $env:COMPUTERNAME" -ForegroundColor White
Write-Host "저장소: $Root"

# ---------------------------------------------------------------- 1. 도구
Step '1. 개발 도구'
$tools = @(
    @{ Name = 'Git';        Cmd = 'git';  Winget = 'Git.Git' },
    @{ Name = 'GitHub CLI'; Cmd = 'gh';   Winget = 'GitHub.cli' },
    @{ Name = 'Python';     Cmd = 'py';   Winget = 'Python.Python.3.14' },
    @{ Name = 'Node.js';    Cmd = 'npm';  Winget = 'OpenJS.NodeJS.LTS' }
)
foreach ($t in $tools) {
    if (-not (Has $t.Cmd) -and $Install) {
        Info "$($t.Name) 설치: winget install --id $($t.Winget) -e"
        winget install --id $t.Winget -e
        Update-SessionPath
    }
    if (Has $t.Cmd) { Ok $t.Name }
    else { Warn "$($t.Name) 없음 → winget install --id $($t.Winget) -e  (또는 -Install로 다시 실행)" }
}

if (Has 'py') {
    $pyv = (& py -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null)
    if ($pyv -eq '3.14') { Ok "Python $pyv (서버 PC와 같음)" }
    else { Warn "Python $pyv — 서버 PC는 3.14. 결과가 달라질 수 있으니 3.14 권장 (winget install --id Python.Python.3.14 -e)" }
}

if (-not (Has 'codex') -and $Install -and (Has 'npm')) {
    Info 'Codex CLI 설치: npm install -g @openai/codex'
    npm install -g @openai/codex
    Update-SessionPath
}
if (Has 'codex') { Ok "Codex CLI $((& codex --version 2>$null) -join ' ')" }
else { Warn 'Codex CLI 없음 → npm install -g @openai/codex  (ax\codex-*.ps1 검토 요청에 필요)' }

if (Has 'claude') { Ok "Claude Code CLI $((& claude --version 2>$null) -join ' ')" }
else { Info 'Claude Code CLI는 없음 — Claude 데스크톱 앱(Code 탭)을 쓰면 없어도 된다' }

$PgBin = $null
$pgDirs = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^\d+$' -and (Test-Path (Join-Path $_.FullName 'bin\psql.exe')) } |
    Sort-Object { [int]$_.Name }
foreach ($d in $pgDirs) { if ([int]$d.Name -ge 16) { $PgBin = Join-Path $d.FullName 'bin' } }
if ($PgBin) {
    Ok "PostgreSQL 클라이언트: $PgBin"
    $svc = Get-Service 'postgresql*' -ErrorAction SilentlyContinue | Where-Object Status -eq 'Running'
    if ($svc) { Ok "PostgreSQL 서비스 실행 중: $(($svc | ForEach-Object Name) -join ', ')" }
    else { Warn 'PostgreSQL 서비스가 실행 중이 아님 (services.msc에서 postgresql-x64-* 시작)' }
} else {
    Warn 'PostgreSQL 16 이상 없음 → https://www.postgresql.org/download/windows/ 에서 16 이상 설치 (포트 5432, postgres 비밀번호는 직접 정해 기억)'
}

# ---------------------------------------------------------------- 2. 계정·로그인
Step '2. 계정·로그인'
if (Has 'git') {
    $gname = (git config --global user.name)
    if ($gname) { Ok "git 사용자: $gname" }
    else { Warn 'git 사용자 미설정 → git config --global user.name "enclu-ghl" ; git config --global user.email "<GitHub 이메일>"' }
}
if (Has 'gh') {
    gh auth status *> $null
    if ($LASTEXITCODE -eq 0) { Ok 'GitHub 로그인됨 (gh)' }
    else { Warn 'GitHub 로그인 필요 → gh auth login  (GitHub.com / HTTPS / 브라우저 로그인), 이어서 gh auth setup-git' }
}
if (Has 'codex') {
    codex login status *> $null
    if ($LASTEXITCODE -eq 0) { Ok 'Codex 로그인됨' }
    else { Warn 'Codex 로그인 필요 → codex login' }
}

# ---------------------------------------------------------------- 3. 저장소
Step '3. 저장소 (메인 + 웹)'
function Show-RepoState([string]$dir, [string]$label) {
    git -C $dir fetch -q 2>$null
    $counts = (git -C $dir rev-list --left-right --count 'HEAD...@{u}' 2>$null)
    $dirty  = (git -C $dir status --porcelain 2>$null)
    if ($counts) {
        $p = $counts -split '\s+'
        if ($p[1] -ne '0') { Warn "$label`: 원격에 새 커밋 $($p[1])개 → git -C `"$dir`" pull" }
        elseif ($p[0] -ne '0') { Warn "$label`: push 안 한 커밋 $($p[0])개" }
        else { Ok "$label`: 원격과 같음 ($((git -C $dir rev-parse --short HEAD)))" }
    } else { Warn "$label`: 원격 비교 실패 (로그인·네트워크 확인)" }
    if ($dirty) { Warn "$label`: 커밋 안 된 변경 있음" }
}
if (Has 'git') {
    Show-RepoState $Root '메인(ENCLU-LMS-LocalVersion)'
    if (-not (Test-Path (Join-Path $WebDir '.git'))) {
        if (Test-Path $WebDir) {
            Warn "웹 폴더가 있지만 git 저장소가 아님: $WebDir — 비우거나 이름을 바꾼 뒤 다시 실행"
        } else {
            Info "웹 저장소 받기: $WebRepo"
            if (Has 'gh') { gh repo clone $WebRepo $WebDir } else { git clone "https://github.com/$WebRepo.git" $WebDir }
        }
    }
    if (Test-Path (Join-Path $WebDir '.git')) {
        $remote = (git -C $WebDir remote get-url origin 2>$null)
        if ($remote -notmatch [regex]::Escape($WebRepo)) { Warn "웹 폴더의 원격이 예상과 다름: $remote" }
        Show-RepoState $WebDir '웹(ENCLU-LMS)'
    }
}

# ---------------------------------------------------------------- 3-1. Claude·Codex 사용자 환경 (비공개 저장소)
Step '3-1. Claude·Codex 사용자 환경 (에이전트·스킬·플러그인·메모리)'
$EnvRepo = Join-Path $HOME 'claude-dev-env'
if (Has 'git') {
    if (-not (Test-Path (Join-Path $EnvRepo '.git'))) {
        Info '받기: enclu-ghl/claude-dev-env (비공개) → 처음이라 플러그인까지 설치'
        if (Has 'gh') { gh repo clone enclu-ghl/claude-dev-env $EnvRepo } else { git clone https://github.com/enclu-ghl/claude-dev-env.git $EnvRepo }
        if (Test-Path (Join-Path $EnvRepo 'sync.ps1')) {
            powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $EnvRepo 'sync.ps1') pull -Plugins -ProjectPath $Root
            Ok 'Claude·Codex 환경을 서버 PC와 같게 맞춤 — Claude 앱·Codex 앱을 다시 열 것'
        } else { Warn 'claude-dev-env를 받지 못함 (gh auth login 확인)' }
    } else {
        Ok "있음: $EnvRepo — 작업 시작 때 sync.ps1 pull, 끝날 때 sync.ps1 push"
    }
}

# ---------------------------------------------------------------- 3-2. 작업 시작·마무리 자동화
Step '3-2. 작업 시작·마무리 자동화 (훅 + 매일 23:30 자동 저장)'
if (Test-Path (Join-Path $Root '.claude\settings.json')) { Ok '훅 설정 있음: 세션 시작 때 점검, 응답마다 마무리 알림, 세션 종료 때 자동 저장' }
else { Warn '.claude\settings.json 없음 — git pull 확인' }
if (Get-ScheduledTask -TaskName 'ENCLU 작업 자동 저장' -ErrorAction SilentlyContinue) { Ok '예약 작업 있음: ENCLU 작업 자동 저장 (매일 23:30)' }
else {
    powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'ax\session-sync.ps1') install
    if (Get-ScheduledTask -TaskName 'ENCLU 작업 자동 저장' -ErrorAction SilentlyContinue) { Ok '예약 작업 등록: ENCLU 작업 자동 저장 (매일 23:30)' }
    else { Warn '예약 작업 등록 실패 — powershell -File ax\session-sync.ps1 install 을 직접 실행' }
}

# ---------------------------------------------------------------- 4. 파이썬 패키지
Step '4. 파이썬 패키지'
if ($SkipPip) { Info '건너뜀 (-SkipPip)' }
elseif (Has 'py') {
    foreach ($req in @((Join-Path $Root 'requirements.txt'), (Join-Path $WebDir 'requirements.txt'))) {
        if (-not (Test-Path $req)) { Warn "없음: $req"; continue }
        Info "pip install -r $req"
        py -m pip install -q --disable-pip-version-check -r $req
        if ($LASTEXITCODE -eq 0) { Ok "설치 완료: $(Split-Path (Split-Path $req -Parent) -Leaf)" }
        else { Warn "pip 설치 실패: $req (위 오류 확인)" }
    }
}

# ---------------------------------------------------------------- 5. .env (PC마다 따로, git 제외)
Step '5. .env 설정 파일'
$DbUser = 'enclu_app'; $DbName = 'enclu_scm'
$envFiles = [ordered]@{
    (Join-Path $UphDir '.env')                     = 'uph'
    (Join-Path $Root '주문파일정리 프로그램\.env')  = 'url'
    (Join-Path $Root '박스추천프로그램\.env')       = 'box'
    (Join-Path $WebDir '.env')                     = 'web'
    (Join-Path $Root '_local_db\.env')             = 'localdb'
}
$missingEnv = @($envFiles.Keys | Where-Object { -not (Test-Path $_) -and (Test-Path (Split-Path $_ -Parent)) })
$DbPw = $null
if ($missingEnv.Count -gt 0 -or $Dump -or $PgBin) {
    $existing = $envFiles.Keys | Where-Object { Test-Path $_ } | Select-Object -First 1
    $m = $null
    if ($existing) { $m = Select-String -Path $existing -Pattern '^(DATABASE_URL|LOCAL_DB_URL)=postgresql:/{2}[^:]+:([^@]*)@localhost' | Select-Object -First 1 }
    if ($m) { $DbPw = [uri]::UnescapeDataString($m.Matches[0].Groups[2].Value) }
    elseif ($env:ENCLU_SETUP_DB_PW) { $DbPw = $env:ENCLU_SETUP_DB_PW }   # 자동 실행·시험용
    elseif ($missingEnv.Count -gt 0 -or $Dump) {
        Write-Host '  로컬 DB 계정(enclu_app) 비밀번호를 정해 입력하세요. 이 PC 전용이며 서버 PC와 달라도 됩니다.' -ForegroundColor White
        $DbPw = Read-Secret '  enclu_app 비밀번호'
        if (-not $DbPw) { Warn '비밀번호가 비어 있어 .env·DB 단계를 건너뜀' }
    }
}
if ($DbPw) {
    $url = "postgresql://${DbUser}:$([uri]::EscapeDataString($DbPw))@localhost:5432/$DbName"
    $stamp = Get-Date -Format 'yyyy-MM-dd'
    foreach ($f in $envFiles.Keys) {
        if (Test-Path $f) { Ok "있음(유지): $f"; continue }
        if (-not (Test-Path (Split-Path $f -Parent))) { continue }
        switch ($envFiles[$f]) {
            'uph' { $lines = @(
                "# 개발 PC용 ($env:COMPUTERNAME, $stamp, ax\setup-dev-pc.ps1 생성) — 로컬 DB",
                "DATABASE_URL=$url",
                "UPH_WATCH_FOLDER=$(Join-Path $UphDir 'Download the Uph file')",
                "UPH_CACHE_DB=$(Join-Path $UphDir 'uph_agent_cache.sqlite3')",
                'UPH_MAPPING_REFRESH_SEC=300',
                'UPH_SKU_AGG_INTERVAL_SEC=604800',
                '# 제어판 접속 코드 — 개발 PC에서 제어판을 열 때만 필요. 값은 서버 PC .env 참고(공개 저장소에 올리지 않음)',
                'UPH_PANEL_ACCESS_CODE=',
                '# 슬랙 멈춤 알림 — 개발 PC는 비워 둔다(운영 알림과 섞이지 않게)',
                'UPH_ALERT_WEBHOOK_URL=') }
            'url' { $lines = @("# 개발 PC용 ($stamp) — 로컬 DB", "DATABASE_URL=$url") }
            'web' { $lines = @("# 개발 PC용 ($stamp) — 로컬 DB", "DATABASE_URL=$url", 'DB_LIMIT_MB=100000') }
            'box' { $lines = @("# 개발 PC용 ($stamp) — 로컬 DB", 'DB_HOST=localhost', 'DB_PORT=5432',
                               "DB_USER=$DbUser", "DB_PASSWORD=$DbPw", "DB_NAME=$DbName") }
            'localdb' { $lines = @("# 개발 PC용 ($stamp) — 로컬 DB", "LOCAL_DB_URL=$url",
                               "PG_BIN=$(if ($PgBin) { $PgBin } else { 'C:\Program Files\PostgreSQL\16\bin' })",
                               'BACKUP_KEEP_DAYS=30', "BACKUP_DIR=$(Join-Path $env:USERPROFILE 'ENCLU_SCM_Backups')") }
        }
        [IO.File]::WriteAllText($f, (($lines -join "`r`n") + "`r`n"), $utf8)
        Ok "만듦: $f"
    }
}

# ---------------------------------------------------------------- 6. 로컬 DB
Step '6. 로컬 DB (enclu_scm)'
function Invoke-Psql([string]$user, [string]$pw, [string]$db, [string]$sql) {
    $env:PGPASSWORD = $pw
    try { $sql | & (Join-Path $PgBin 'psql.exe') -h localhost -p 5432 -U $user -d $db -X -q -t -A -v ON_ERROR_STOP=1 -f - 2>&1 }
    finally { Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue }
}
$TableCount = $null
if (-not $PgBin) { Info 'PostgreSQL이 없어 건너뜀' }
elseif (-not $DbPw) { Info '비밀번호가 없어 건너뜀' }
else {
    $r = Invoke-Psql $DbUser $DbPw $DbName "select count(*) from information_schema.tables where table_schema='public';"
    if ($LASTEXITCODE -eq 0) {
        $TableCount = [int](($r | Select-Object -Last 1).ToString().Trim())
        Ok "접속 성공 — 테이블 ${TableCount}개"
    } else {
        Info 'enclu_app 접속 실패 → 계정·DB 생성을 시도합니다 (postgres 관리자 비밀번호 필요)'
        $suPw = Read-Secret '  postgres(관리자) 비밀번호 — PostgreSQL 설치 때 정한 값'
        $q = $DbPw.Replace("'", "''")
        $sql = @"
DO `$`$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$DbUser') THEN
    CREATE ROLE $DbUser LOGIN PASSWORD '$q';
  END IF;
END `$`$;
"@
        $r1 = Invoke-Psql 'postgres' $suPw 'postgres' $sql
        if ($LASTEXITCODE -ne 0) { Warn "계정 생성 실패: $($r1 -join ' ')" }
        else {
            $exists = Invoke-Psql 'postgres' $suPw 'postgres' "select 1 from pg_database where datname='$DbName';"
            if (-not ($exists -match '1')) {
                $r2 = Invoke-Psql 'postgres' $suPw 'postgres' "CREATE DATABASE $DbName OWNER $DbUser ENCODING 'UTF8' TEMPLATE template0;"
                if ($LASTEXITCODE -ne 0) { Warn "DB 생성 실패: $($r2 -join ' ')" } else { Ok "DB 생성: $DbName (소유자 $DbUser)" }
            }
            $r = Invoke-Psql $DbUser $DbPw $DbName "select count(*) from information_schema.tables where table_schema='public';"
            if ($LASTEXITCODE -eq 0) { $TableCount = [int](($r | Select-Object -Last 1).ToString().Trim()); Ok "접속 성공 — 테이블 ${TableCount}개" }
            else { Warn "enclu_app으로 접속 실패 — 계정이 이미 다른 비밀번호로 있을 수 있음: $($r -join ' ')" }
        }
        $suPw = $null
    }

    if ($Dump) {
        if (-not (Test-Path $Dump)) { Warn "백업 파일 없음: $Dump" }
        elseif ($null -eq $TableCount) { Warn '접속이 안 돼 복원하지 않음' }
        elseif ($TableCount -gt 0) { Warn "DB에 이미 테이블 ${TableCount}개가 있어 복원하지 않음 — 새로 받으려면 DB를 지우고(DROP DATABASE) 다시 실행" }
        else {
            $tmp = Join-Path $env:TEMP "enclu_restore_$PID.sql"
            try {
                if ($Dump -like '*.gz') {
                    Info '압축 해제 중...'
                    py -c "import gzip,shutil,sys; shutil.copyfileobj(gzip.open(sys.argv[1],'rb'), open(sys.argv[2],'wb'))" $Dump $tmp
                } else { Copy-Item $Dump $tmp }
                Info "복원 중 (수 분 걸릴 수 있음): $Dump"
                $env:PGPASSWORD = $DbPw
                & (Join-Path $PgBin 'psql.exe') -h localhost -p 5432 -U $DbUser -d $DbName -X -q -v ON_ERROR_STOP=1 -f $tmp *> (Join-Path $env:TEMP 'enclu_restore.log')
                $code = $LASTEXITCODE
                Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
                if ($code -eq 0) {
                    $r = Invoke-Psql $DbUser $DbPw $DbName "select count(*) from information_schema.tables where table_schema='public';"
                    Ok "복원 완료 — 테이블 $(($r | Select-Object -Last 1))개"
                } else { Warn "복원 실패 — 로그: $(Join-Path $env:TEMP 'enclu_restore.log')" }
            } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
        }
    } elseif ($TableCount -eq 0) {
        Info 'DB가 비어 있음 — 서버 PC 백업(enclu_scm_YYYYMMDD.sql.gz)을 받아 -Dump <경로> 로 다시 실행'
    }
}

# ---------------------------------------------------------------- 7. 시험
Step '7. 시험'
if ($SkipTests -or -not (Has 'py')) { Info '건너뜀' }
else {
    foreach ($d in @((Join-Path $UphDir 'tests'), (Join-Path $Root '_local_db\tests'), (Join-Path $WebDir 'tests'))) {
        if (-not (Test-Path $d)) { continue }
        $out = (py -B -m unittest discover -s $d 2>&1 | ForEach-Object { "$_" })
        $summary = ($out | Where-Object { $_ -match '^(Ran |OK|FAILED)' }) -join ' / '
        if ($LASTEXITCODE -eq 0) { Ok "$d — $summary" } else { Warn "$d 실패 — $summary" }
    }
}

# ---------------------------------------------------------------- 요약
Step '요약'
if ($Issues.Count -eq 0) { Write-Host '  모든 항목 정상. 이 PC에서 개발을 시작할 수 있습니다.' -ForegroundColor Green }
else {
    Write-Host "  남은 할 일 $($Issues.Count)개:" -ForegroundColor Yellow
    $i = 1; foreach ($x in $Issues) { Write-Host "   $i. $x"; $i++ }
    Write-Host '  처리한 뒤 이 스크립트를 다시 실행하면 됩니다.'
}
