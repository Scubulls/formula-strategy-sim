@echo off
setlocal
title F1 Strategy Sim
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>&1 || (echo HATA: uv bulunamadi. & goto :fail)
where npm >nul 2>&1 || (echo HATA: Node.js / npm bulunamadi. & goto :fail)

echo [1/4] Python paketleri kuruluyor...
uv sync --all-packages --python 3.12 || goto :fail

echo [2/4] Sezon verileri...
if not exist "data\catalog\2026\race_results.parquet" (
  uv run --no-sync --python 3.12 f1-pipeline sync-github || goto :fail
)

echo [3/4] 2022 Macaristan yaris verisi (ilk seferde birkac dakika surebilir)...
if not exist "data\processed\2022_hungary_R\calibration.json" (
  uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R || goto :fail
)

echo [4/4] Arayuz paketleri...
if not exist "apps\web\node_modules\next\package.json" (
  pushd apps\web
  call npm install || (popd & goto :fail)
  popd
)

start "F1 Strategy Sim API" cmd /k uv run --no-sync --python 3.12 uvicorn f1_api.main:app --host 127.0.0.1 --port 8000
start "F1 Strategy Sim Web" /d "%~dp0apps\web" cmd /k npm run dev
echo Aciliyor: http://localhost:3000
timeout /t 12 /nobreak >nul
start "" http://localhost:3000
exit /b 0

:fail
echo.
echo Bir adim basarisiz oldu. Bu pencerenin ekran goruntusunu Claude'a gonder.
pause
exit /b 1
