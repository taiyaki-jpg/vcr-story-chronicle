@echo off
chcp 65001 > nul
cd /d "%~dp0"

set PORT=8765
set URL=http://localhost:%PORT%/index.html

echo ================================================
echo   VCR STORY Chronicle ローカルサーバー起動中...
echo   URL: %URL%
echo   終了するときはこのウィンドウを閉じてください
echo ================================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
  start "" /b cmd /c "timeout /t 1 /nobreak >nul & start %URL%"
  py -3 tools\live_radar_server.py --port %PORT%
  goto :end
)

where python >nul 2>nul
if %errorlevel%==0 (
  start "" /b cmd /c "timeout /t 1 /nobreak >nul & start %URL%"
  python tools\live_radar_server.py --port %PORT%
  goto :end
)

echo [エラー] Python が見つかりませんでした。
pause

:end
