@echo off
chcp 65001 > nul
cd /d "%~dp0"

echo ================================================
echo   VCR STORY Chronicle 未検証候補収集 (旧収集器)
echo   ※ work/candidates_summary.json に出力します
echo   ※ 正本 data/summary.json は上書きしません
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
