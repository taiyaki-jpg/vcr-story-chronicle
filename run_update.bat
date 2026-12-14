@echo off
chcp 65001 > nul
cd /d "%~dp0"

echo ================================================
echo   VCR STORY Chronicle データ自動更新 (config.json)
echo ================================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 summarize_streams.py --config config.json
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python summarize_streams.py --config config.json
  goto :done
)

echo [エラー] Python が見つかりませんでした。
echo Microsoft Store または https://www.python.org/ から Python をインストールしてください。

:done
echo.
pause
