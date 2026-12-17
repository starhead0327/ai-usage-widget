<#
AI 사용량 위젯을 현재 사용자 계정에 설치한다. 관리자 권한은 필요 없다.
  설치·재설치: 설치.bat 더블클릭 또는 powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
  제거:        제거.bat 더블클릭 또는 같은 명령에 -Uninstall
#>
param([switch]$Uninstall, [switch]$Pause)

$ErrorActionPreference = 'Stop'
$TaskName = 'AI Usage Widget - Collect'
$Root = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $env:LOCALAPPDATA 'ai-usage-widget'
$App = Join-Path $DataDir 'app'
$Venv = Join-Path $DataDir 'venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Pythonw = Join-Path $Venv 'Scripts\pythonw.exe'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'AI Usage Widget.lnk'
$StartMenu = [Environment]::GetFolderPath('Programs')
$RunShortcut = Join-Path $StartMenu 'AI Usage Widget.lnk'
$UninstallShortcut = Join-Path $StartMenu 'AI Usage Widget - Uninstall.lnk'
$PythonHelp = 'Python 3.11 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치한 뒤 다시 실행하세요.'

function Assert-ExitCode([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What 실패(종료 코드 $LASTEXITCODE)" }
}

function Save-Shortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$Folder) {
    $Link = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $Link.TargetPath = $Target
    $Link.Arguments = $Arguments
    $Link.WorkingDirectory = $Folder
    $Link.Description = 'AI 사용량 위젯'
    $Link.Save()
}

function Wait-Enter {
    # 시작 메뉴에서 실행하면 창이 바로 닫혀 결과를 읽을 수 없다.
    if ($Pause) { Read-Host 'Enter를 누르면 창이 닫힙니다' | Out-Null }
}

function Stop-Widget {
    Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
        Where-Object { $_.CommandLine -match '-m (display\.windows\.(tray_app|services)|collector\.main --once)' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Test-Venv {
    # 만들다 끊겼거나 원본 Python이 사라진 가상환경은 쓸 수 없다.
    if (-not (Test-Path $Python)) { return $false }
    try { & $Python -m pip --version 2>$null | Out-Null } catch { return $false }
    return $LASTEXITCODE -eq 0
}

function Find-Python {
    # PATH에 없어도 찾도록 설치 기록도 본다. Microsoft Store판은 LOCALAPPDATA에 쓴 파일을
    # 전용 폴더로 돌려 가상환경을 만들 수 없으므로 뺀다.
    $Candidates = @(Get-Command python.exe -All -ErrorAction SilentlyContinue | ForEach-Object Source)
    foreach ($Hive in 'HKCU:', 'HKLM:') {
        $Candidates += Get-ItemProperty "$Hive\Software\Python\PythonCore\*\InstallPath" -ErrorAction SilentlyContinue |
            ForEach-Object ExecutablePath
    }
    $Check = "import sys, tkinter, venv; sys.exit(not (sys.version_info >= (3, 11) and sys.maxsize > 2**32 and 'WindowsApps' not in sys.base_prefix))"
    foreach ($Candidate in $Candidates) {
        if (-not $Candidate -or -not (Test-Path $Candidate)) { continue }
        try { & $Candidate -c $Check 2>$null | Out-Null } catch { continue }
        if ($LASTEXITCODE -eq 0) { return $Candidate }
    }
}

function Install-Python {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw $PythonHelp }
    Write-Host '위젯을 실행하려면 Python이 필요합니다. Microsoft의 winget으로 공식 Python 3.14를 설치합니다.'
    Write-Host '계속하면 Python과 winget의 사용 약관에 동의하는 것으로 처리됩니다.'
    if ((Read-Host '설치할까요? (Y/N)') -notmatch '^[Yyㅛ]') { throw '설치를 취소했습니다.' }
    winget install --id Python.Python.3.14 -e --source winget --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Host
}

# trap은 적힌 위치와 관계없이 아래 전체에 적용된다.
trap {
    if ($Uninstall) {
        Write-Host "제거 실패: $_" -ForegroundColor Red
    } else {
        # 설치가 중간에 실패하면 기존 트레이 앱을 다시 띄운다.
        if (Test-Path $Shortcut) { Start-Process $Shortcut }
        Write-Host "설치 실패: $_" -ForegroundColor Red
    }
    Wait-Enter
    exit 1
}

if ($Uninstall) {
    Stop-Widget
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    foreach ($Item in $Shortcut, $App, $Venv, $RunShortcut, $UninstallShortcut) {
        if (Test-Path $Item) { Remove-Item $Item -Recurse -Force }
    }
    Write-Host "위젯을 제거했습니다. 설정과 사용량 기록은 남아 있습니다: $DataDir"
    Wait-Enter
    exit 0
}

Stop-Widget   # 실행 중이면 패키지 파일이 잠겨 갱신할 수 없다

# 1. 프로그램 복사 (내려받은 폴더를 지우거나 옮겨도 계속 동작하도록)
if ($Root -ne $App) {
    New-Item -ItemType Directory -Force $App | Out-Null
    Remove-Item "$App\*" -Recurse -Force
    foreach ($Item in 'collector', 'display', 'scripts', 'requirements.txt') {
        Copy-Item -LiteralPath (Join-Path $Root $Item) $App -Recurse   # 경로에 [ ]가 있어도 복사
    }
}

# 2. 전용 가상환경
if (-not (Test-Venv)) {
    $BasePython = Find-Python
    if (-not $BasePython) {
        Install-Python
        $BasePython = Find-Python
        if (-not $BasePython) { throw $PythonHelp }
    }
    Write-Host '위젯을 설치하는 중입니다. 1-2분 걸릴 수 있습니다.'
    & $BasePython -m venv --clear $Venv
    Assert-ExitCode '가상환경 생성'
}
& $Python -m pip install --quiet --disable-pip-version-check -r (Join-Path $App 'requirements.txt')
Assert-ExitCode '패키지 설치'

# 실행할 수 없는데 설치했다고 알리지 않도록 먼저 불러 본다.
Push-Location $App
try { & $Python -c "import display.windows.tray_app" }
finally { Pop-Location }
if ($LASTEXITCODE -ne 0) {
    throw '위젯을 실행할 수 없습니다. 윈도우의 스마트 앱 컨트롤이나 백신이 파일을 막았을 수 있습니다. README의 문제 해결을 확인하세요.'
}

# 3. 주기 수집 (주기는 collector/config.py에서 관리)
Push-Location $App
try { $Minutes = [int](& $Python -c "from collector import config; print(config.COLLECT_INTERVAL_MIN)") }
finally { Pop-Location }
Assert-ExitCode '수집 주기 확인'

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument '-m collector.main --once' -WorkingDirectory $App
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -Force -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description 'AI 서비스 사용량을 usage.json에 저장' | Out-Null

# 4. 로그인 시 트레이 앱 자동 실행, 시작 메뉴의 실행과 제거
Save-Shortcut $Shortcut $Pythonw '-m display.windows.tray_app' $App
Save-Shortcut $RunShortcut $Pythonw '-m display.windows.tray_app' $App
$Script = Join-Path $App 'scripts\install_windows.ps1'
Save-Shortcut $UninstallShortcut (Get-Command powershell.exe).Source "-NoProfile -ExecutionPolicy Bypass -File `"$Script`" -Uninstall -Pause" $DataDir

# 5. 바로 시작 (로그인할 때와 같은 바로가기로 실행)
Start-Process $Shortcut
Write-Host '설치했습니다. 잠시 뒤 열리는 설정 창에서 사용하는 서비스를 선택하세요.'
Write-Host '설정을 이미 마쳤다면 창 없이 작업 표시줄에 아이콘만 나타납니다.'
