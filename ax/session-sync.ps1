<#
  작업 시작·마무리 도우미 — Claude Code 훅과 매일 밤 예약 작업이 부른다 (2026-12-01 결정).

    start     SessionStart 훅. 두 저장소를 fetch해 원격 새 커밋·커밋 안 된 변경을 알려 주고,
              Claude가 첫 응답에서 '작업 시작'(pull + sync.ps1 pull)을 묻게 한다.
    remind    Stop 훅. 커밋 안 됐거나 push 안 된 것이 있으면 1시간에 한 번 '작업 마무리'를 알려 준다.
    end       SessionEnd 훅. autosave를 별도 창 없이 띄우고 바로 끝난다 (훅 시간 제한 회피).
    autosave  '작업 마무리'가 누락된 변경을 비밀값·업무파일 검사 후 자동 커밋 → pull --rebase → push,
              이어서 sync.ps1 push. 검사에 걸리면 커밋하지 않고 기록만 남긴다 (다음 세션 시작 때 알림).
    install   이 PC에 매일 23:30 autosave 예약 작업 등록 (PC마다 한 번, setup-dev-pc.ps1이 부른다).

  상태·로그: %LOCALAPPDATA%\enclu-session-sync (저장소 밖)
#>
param([Parameter(Position = 0)][ValidateSet('start', 'remind', 'end', 'autosave', 'install')][string]$Mode = 'start')

$ErrorActionPreference = 'Continue'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8

$Root = Split-Path $PSScriptRoot -Parent
$Repos = @(
    @{ Name = '메인'; Path = $Root },
    @{ Name = '웹(ENCLU-LMS)'; Path = (Join-Path $Root '웹으로 진행 중인 건') }
) | Where-Object { Test-Path (Join-Path $_.Path '.git') }
$State = Join-Path $env:LOCALAPPDATA 'enclu-session-sync'
New-Item -ItemType Directory -Force $State | Out-Null
$LogFile = Join-Path $State 'autosave.log'
$PendingFile = Join-Path $State 'pending-notice.txt'   # 다음 세션 시작 때 보여 줄 자동 저장 결과
$RemindFile = Join-Path $State 'last-remind.txt'
$TaskName = 'ENCLU 작업 자동 저장'

# core.quotePath=false: 한글 파일명을 "\354..."로 감싸지 않게 (안 하면 업무파일 검사를 빠져나간다)
function G { & git -c core.quotePath=false -C $args[0] @($args | Select-Object -Skip 1) 2>$null }
function Log([string]$m) { [IO.File]::AppendAllText($LogFile, "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m`r`n", $utf8) }
function Emit($obj) { [Console]::Out.Write(($obj | ConvertTo-Json -Compress -Depth 5)) }

function RepoState($r) {
    $dirty = @(G $r.Path status --porcelain | Where-Object { $_ })
    $ahead = [int](G $r.Path rev-list --count '@{u}..HEAD')
    $behind = [int](G $r.Path rev-list --count 'HEAD..@{u}')
    [pscustomobject]@{ Name = $r.Name; Dirty = $dirty.Count; Ahead = $ahead; Behind = $behind }
}

# ---------------------------------------------------------------- start
if ($Mode -eq 'start') {
    $lines = foreach ($r in $Repos) {
        G $r.Path fetch -q | Out-Null
        $s = RepoState $r
        "- $($s.Name): 원격 새 커밋 $($s.Behind)개 / 안 올린 커밋 $($s.Ahead)개 / 커밋 안 된 변경 $($s.Dirty)개"
    }
    $notice = ''
    if (Test-Path $PendingFile) {
        $notice = (Get-Content $PendingFile -Raw -Encoding UTF8).Trim()
        Remove-Item $PendingFile -Force
    }
    $ctx = @"
[작업 시작 점검 — PC: $env:COMPUTERNAME, $(Get-Date -Format 'yyyy-MM-dd HH:mm')]
$($lines -join "`n")
$(if ($notice) { "지난번 자동 저장 결과:`n$notice`n" })
지시: 사용자의 첫 메시지에 답하기 전에 '작업 시작'(두 저장소 git pull + sync.ps1 pull)을 진행할지 먼저 묻는다.
원격 새 커밋이 있거나 커밋 안 된 변경이 있으면 그 내용을 함께 알린다. 자동 저장이 차단된 기록이 있으면 원인 파일을 함께 보여 주고 처리 방법을 묻는다.
대화가 끝나 가는 것 같으면(퇴근·종료·마무리 등의 말) '오늘 작업 마무리'를 진행할지 묻는다.
"@
    $msg = "작업 시작 점검: " + (($lines | ForEach-Object { $_.TrimStart('- ') }) -join ' | ')
    if ($notice) { $msg += " | 지난번 자동 저장 결과 있음" }
    Emit @{ systemMessage = $msg; hookSpecificOutput = @{ hookEventName = 'SessionStart'; additionalContext = $ctx } }
    exit 0
}

# ---------------------------------------------------------------- remind
if ($Mode -eq 'remind') {
    if (Test-Path $RemindFile) {
        $last = [datetime]::Parse((Get-Content $RemindFile -Raw).Trim())
        if (((Get-Date) - $last).TotalMinutes -lt 60) { exit 0 }
    }
    $todo = foreach ($r in $Repos) {
        $s = RepoState $r
        if ($s.Dirty -or $s.Ahead) { "$($s.Name) 변경 $($s.Dirty)개·안 올린 커밋 $($s.Ahead)개" }
    }
    if (-not $todo) { exit 0 }
    Set-Content $RemindFile (Get-Date -Format 'o')
    Emit @{ systemMessage = "아직 GitHub에 안 올라간 작업: $($todo -join ', '). 끝낼 때 '오늘 작업 마무리'라고 하면 커밋·push합니다 (누락되면 세션 종료·매일 23:30에 자동 저장)." }
    exit 0
}

# ---------------------------------------------------------------- end
if ($Mode -eq 'end') {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", 'autosave')
    exit 0
}

# ---------------------------------------------------------------- install
if ($Mode -eq 'install') {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" autosave"
    $trigger = New-ScheduledTaskTrigger -Daily -At '23:30'
    $set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $set -Force `
        -Description "'작업 마무리' 누락분을 비밀값 검사 후 자동 커밋·push (ax\session-sync.ps1)" | Out-Null
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($t) { Write-Output "예약 작업 등록: $TaskName (매일 23:30)"; exit 0 } else { Write-Output '예약 작업 등록 실패'; exit 1 }
}

# ---------------------------------------------------------------- autosave
# 한 번에 하나만 (훅과 예약 작업이 겹칠 때)
$lock = Join-Path $State 'autosave.lock'
if ((Test-Path $lock) -and ((Get-Date) - (Get-Item $lock).LastWriteTime).TotalMinutes -lt 20) { exit 0 }
Set-Content $lock $PID
try {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
    # 공개 저장소 — 비밀값·접속주소·업무 데이터 파일은 절대 자동으로 올리지 않는다
    $SecretPattern = 'postgres(ql)?://[^:\s]+:[^@\s*<{]{4,}@|hooks\.slack\.com/services/|sk-[A-Za-z0-9_-]{20,}|gh[pous]_[A-Za-z0-9]{20,}|github_pat_|xox[abpr]-[0-9A-Za-z-]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|(?i)(password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*["''][^"''\s]{6,}["'']'
    $IpPattern = '\b(?:\d{1,3}\.){3}\d{1,3}\b'
    $IpAllowed = '^(127\.0\.0\.1|0\.0\.0\.0|255\.255\.255\.\d+)$'
    $BadFile = '(^|/)\.env($|\.)|credentials|\.(pem|key|pfx|p12)$|접속정보|\.(xlsx|xlsm|xls|csv|zip|7z|db|sqlite3?|dump|bak|backup)$'
    $notes = @()

    foreach ($r in $Repos) {
        $s = RepoState $r
        if (-not $s.Dirty -and -not $s.Ahead) { continue }
        if ($s.Dirty) {
            G $r.Path add -A | Out-Null
            $names = @(G $r.Path diff --cached --name-only | Where-Object { $_ })
            $why = @()
            $why += $names | Where-Object { $_ -match $BadFile } | ForEach-Object { "파일 $_" }
            foreach ($n in $names) {
                $full = Join-Path $r.Path $n
                if ((Test-Path $full) -and (Get-Item $full).Length -gt 5MB) { $why += "큰 파일 $n" }
            }
            $added = G $r.Path diff --cached -U0 --no-color --no-ext-diff | Where-Object { $_ -match '^\+' -and $_ -notmatch '^\+\+\+' }
            if ($added | Select-String -Pattern $SecretPattern) { $why += '비밀값으로 보이는 줄' }
            $ips = $added | Select-String -Pattern $IpPattern -AllMatches | ForEach-Object { $_.Matches.Value } | Where-Object { $_ -notmatch $IpAllowed }
            if ($ips) { $why += "IP 주소 $(@($ips | Select-Object -Unique) -join ', ')" }
            if ($why) {
                G $r.Path reset -q | Out-Null
                $notes += "[$($r.Name)] 자동 저장 차단 — $($why -join '; '). 커밋 안 된 변경 $($s.Dirty)개 그대로 남김."
                Log "BLOCK $($r.Name): $($why -join '; ')"
                continue
            }
            G $r.Path commit -q -m "wip: 자동 저장 — $env:COMPUTERNAME $stamp ('작업 마무리' 누락분)" | Out-Null
            if ($LASTEXITCODE -ne 0) { $notes += "[$($r.Name)] 자동 커밋 실패"; Log "COMMIT-FAIL $($r.Name)"; continue }
            Log "COMMIT $($r.Name): 파일 $($names.Count)개"
        }
        G $r.Path pull --rebase -q | Out-Null
        if ($LASTEXITCODE -ne 0) {
            G $r.Path rebase --abort | Out-Null
            $notes += "[$($r.Name)] 다른 PC 커밋과 충돌해 push 못 함 — 로컬 커밋으로 남김. 직접 pull 후 정리 필요."
            Log "PULL-CONFLICT $($r.Name)"; continue
        }
        G $r.Path push -q | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $head = G $r.Path rev-parse --short HEAD
            $notes += "[$($r.Name)] 자동 저장 완료 — push $head ($stamp)"
            Log "PUSH $($r.Name) $head"
        } else { $notes += "[$($r.Name)] push 실패 — 로컬 커밋으로 남김"; Log "PUSH-FAIL $($r.Name)" }
    }

    # Claude·Codex 사용자 환경 (비밀값 검사는 sync.ps1이 한다)
    $sync = Join-Path $HOME 'claude-dev-env\sync.ps1'
    if (Test-Path $sync) {
        $out = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $sync push 2>&1 | Out-String
        $code = $LASTEXITCODE
        Log "SYNC-PUSH exit=$code"
        if ($code -ne 0) { $notes += "[사용자 환경] sync.ps1 push 실패(exit $code) — 직접 실행해 확인 필요" }
    }

    if ($notes) {
        $prev = if (Test-Path $PendingFile) { (Get-Content $PendingFile -Raw -Encoding UTF8) } else { '' }
        [IO.File]::WriteAllText($PendingFile, ($prev + ($notes -join "`r`n") + "`r`n"), $utf8)
    }
} finally {
    Remove-Item $lock -Force -ErrorAction SilentlyContinue
}
exit 0
