@echo off
REM WZDM LiveRecord — offline demo on http://localhost:8000 with a local Postgres.
REM This uses PGlite (real PostgreSQL in a local data directory) so nothing leaves the machine.
setlocal
cd /d "%~dp0backend"

set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
  echo [setup] creating virtual environment
  py -3.13 -m venv .venv
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r requirements.txt
)

if not exist "..\frontend\dist\index.html" (
  echo [setup] building the web app
  pushd ..\frontend
  call npm install
  call npm run build
  popd
)

if not exist "..\devdb\node_modules" (
  echo [setup] installing the local demo database
  pushd ..\devdb
  call npm install
  popd
)

echo [db] starting local Postgres on 127.0.0.1:5433
start "LiveRecord demo database" /min cmd /c "cd /d "%~dp0devdb" && npm start"

echo [db] waiting for the database
timeout /t 6 /nobreak >nul

set DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/postgres
set DB_POOL_MAX=1

"%PY%" -m scripts.migrate || goto :error
"%PY%" -m scripts.seed || goto :error
"%PY%" -m scripts.seed_phase2 || goto :error

echo [run] WZDM LiveRecord on http://localhost:8000
"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
exit /b 0

:error
echo [error] demo database did not start — close the "LiveRecord demo database" window and retry
pause
exit /b 1
