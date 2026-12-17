@echo off
chcp 65001 >nul
title AI 사용량 위젯 제거
if not exist "%~dp0scripts\install_windows.ps1" (
  echo 압축을 먼저 풀어 주세요.
  echo ZIP 파일을 오른쪽 클릭하고 "압축 풀기"를 누른 뒤, 풀린 폴더에서 다시 실행하세요.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_windows.ps1" -Uninstall
echo.
pause
