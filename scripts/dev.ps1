# F1 Strategy Sim — One-Command Dev Launcher (Windows PowerShell)
# Starts FastAPI backend (:8000) and Next.js frontend (:3000) in separate windows.

$Root = Split-Path -Parent $PSScriptRoot
Write-Host "Starting F1 Strategy Sim from $Root ..." -ForegroundColor Cyan

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root'; uv run --python 3.12 uvicorn f1_api.main:app --reload --host 127.0.0.1 --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\apps\web'; if (Test-Path .next) { Remove-Item -Recurse -Force .next }; npm run dev"

Write-Host "API Docs : http://127.0.0.1:8000/docs" -ForegroundColor Green
Write-Host "Web UI   : http://localhost:3000" -ForegroundColor Green
