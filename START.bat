@echo off
setlocal
title Formula Strategy Sim
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set "CURL=%SystemRoot%\System32\curl.exe"
set "API=http://127.0.0.1:8000/health"
set "WEB=http://localhost:3000"

rem Already running? Then only open the page: installing would replace files in use.
set "API_UP=" & set "WEB_UP="
"%CURL%" -s -m 3 %API% 2>nul | findstr /c:"formula-strategy-sim-api" >nul && set "API_UP=1"
"%CURL%" -s -m 20 %WEB% 2>nul | findstr /c:"Formula Strategy Sim" >nul && set "WEB_UP=1"
if defined API_UP if defined WEB_UP (
  echo The app is already running.
  goto :open
)
if not defined API_UP call :port_free 8000 || goto :fail
if not defined WEB_UP call :port_free 3000 || goto :fail

where uv >nul 2>&1 || (echo ERROR: uv not found. Install it from https://docs.astral.sh/uv/ & goto :fail)
where npm >nul 2>&1 || (echo ERROR: Node.js / npm not found. Install it from https://nodejs.org/ & goto :fail)

if defined API_UP (
  echo [1/4] The API is already running, skipping the Python steps.
  goto :web
)
echo [1/4] Installing Python packages...
uv sync --all-packages --python 3.12 || goto :fail

echo [2/4] Season data...
if not exist "data\catalog\2026\race_results.parquet" (
  uv run --no-sync --python 3.12 f1-pipeline sync-github || goto :fail
)

echo [3/4] 2022 Hungary race data, may take a few minutes the first time...
if not exist "data\processed\2022_hungary_R\calibration.json" (
  uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R || goto :fail
)
start "Formula Strategy Sim API" cmd /k uv run --no-sync --python 3.12 uvicorn f1_api.main:app --host 127.0.0.1 --port 8000

:web
if defined WEB_UP goto :wait
echo [4/4] Web packages...
if not exist "apps\web\node_modules\next\package.json" (
  pushd apps\web
  call npm install || (popd & goto :fail)
  popd
)
start "Formula Strategy Sim Web" /d "%~dp0apps\web" cmd /k npm run dev

:wait
echo Starting the servers...
call :wait_for "%API%" || (echo ERROR: The API did not start. Check the "Formula Strategy Sim API" window. & goto :fail)
call :wait_for "%WEB%" || (echo ERROR: The web app did not start. Check the "Formula Strategy Sim Web" window. & goto :fail)

:open
echo Ready: %WEB%
if not defined F1_NO_BROWSER start "" %WEB%
exit /b 0

:port_free
netstat -ano | findstr /r /c:":%1 .*LISTENING" >nul || exit /b 0
echo ERROR: Port %1 is in use by another program.
exit /b 1

:wait_for
for /l %%i in (1,1,60) do (
  "%CURL%" -s -f -m 20 -o nul %1 && exit /b 0
  ping -n 3 127.0.0.1 >nul
)
exit /b 1

:fail
echo.
echo A step failed. Send a screenshot of this window to Claude.
if not defined F1_NO_BROWSER pause
exit /b 1
