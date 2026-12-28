@echo off
rem Starts the analysis API (8000) and the agent page (8001).
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined UPSTAGE_API_KEY (
  echo UPSTAGE_API_KEY is not set. See docs\AGENT.md
  pause
  exit /b 1
)
start "Analysis API 8000" "%PY%" -m uvicorn backend.main:app --port 8000
start "Agent 8001" "%PY%" -m uvicorn agent.server:app --port 8001
timeout /t 8 /nobreak >nul
start "" http://127.0.0.1:8001/
