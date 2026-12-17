<#
AI 사용량 위젯을 현재 사용자 계정에 설치한다. 관리자 권한은 필요 없다.
  설치·재설치: powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
  제거:        powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1 -Uninstall
#>
param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$TaskName = 'AI Usage Widget - Collect'
$Root = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $env:LOCALAPPDATA 'ai-usage-widget'
$Venv = Join-Path $DataDir 'venv'   # OneDrive가 동기화하지 않도록 프로젝트 밖에 둔다
$Python = Join-Path $Venv 'Scripts\python.exe'
$Pythonw = Join-Path $Venv 'Scripts\pythonw.exe'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'AI Usage Widget.lnk'

function Assert-ExitCode([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What 실패(종료 코드 $LASTEXITCODE)" }
}

function Stop-Tray {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -match 'display\.windows\.tray_app' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Test-Venv {
    # 만들다 끊겼거나 원본 Python이 사라진 가상환경은 쓸 수 없다.
    if (-not (Test-Path $Python)) { return $false }
    try { & $Python -m pip --version 2>$null | Out-Null } catch { return $false }
    return $LASTEXITCODE -eq 0
}

if ($Uninstall) {
    Stop-Tray
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    if (Test-Path $Shortcut) { Remove-Item $Shortcut }
    Write-Host "자동 실행과 예약 작업을 제거했습니다. 남은 데이터: $DataDir"
    exit 0
}

# 설치가 중간에 실패하면 기존 트레이 앱을 다시 띄운다.
trap {
    if (Test-Path $Shortcut) { Start-Process $Shortcut }
    Write-Host "설치 실패: $_" -ForegroundColor Red
    exit 1
}
Stop-Tray   # 실행 중이면 패키지 파일이 잠겨 갱신할 수 없다

# 1. 전용 가상환경
if (-not (Test-Venv)) {
    # Python이 없으면 명령이 없거나 Microsoft Store 안내용 가짜 실행 파일이 응답한다.
    try { python -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>$null } catch { $global:LASTEXITCODE = 1 }
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.11 이상이 필요합니다. https://www.python.org/downloads/ 에서 "Add python.exe to PATH"를 켜고 설치한 뒤, PowerShell을 새로 열어 다시 실행하세요.'
    }
    # Microsoft Store판은 LOCALAPPDATA에 쓴 파일을 전용 폴더로 돌려, 만든 가상환경을 찾을 수 없다.
    $StoreMessage = 'Microsoft Store판 Python으로는 설치할 수 없습니다. https://www.python.org/downloads/ 에서 "Add python.exe to PATH"를 켜고 설치한 뒤, PowerShell을 새로 열어 다시 실행하세요.'
    python -c "import sys; sys.exit('WindowsApps' in sys.base_prefix)"
    if ($LASTEXITCODE -ne 0) { throw $StoreMessage }
    python -m venv --clear $Venv
    Assert-ExitCode '가상환경 생성'
    if (-not (Test-Path $Python)) { throw $StoreMessage }
}
& $Python -m pip install --quiet --disable-pip-version-check -r (Join-Path $Root 'requirements.txt')
Assert-ExitCode '패키지 설치'

# 2. 주기 수집 (주기는 collector/config.py에서 관리)
Push-Location $Root
try { $Minutes = [int](& $Python -c "from collector import config; print(config.COLLECT_INTERVAL_MIN)") }
finally { Pop-Location }
Assert-ExitCode '수집 주기 확인'

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument '-m collector.main --once' -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -Force -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description 'AI 서비스 사용량을 usage.json에 저장' | Out-Null

# 3. 로그인 시 트레이 앱 자동 실행
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
$Link.TargetPath = $Pythonw
$Link.Arguments = '-m display.windows.tray_app'
$Link.WorkingDirectory = $Root
$Link.Description = 'AI 사용량 위젯'
$Link.Save()

# 4. 바로 시작 (로그인할 때와 같은 바로가기로 실행)
Start-Process $Shortcut
Write-Host "설치했습니다. ${Minutes}분마다 수집하고, 로그인하면 트레이 앱이 자동으로 실행됩니다."
