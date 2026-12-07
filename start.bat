@echo off
REM WZDM LiveRecord — start API + built web app on http://localhost:8000
setlocal
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
  echo [setup] creating virtual environment
  py -3.13 -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

if not exist "..\frontend\dist\index.html" (
  echo [setup] building the web app
  pushd ..\frontend
  call npm install
  call npm run build
  popd
)

if not exist ".secrets\db_url.txt" if not exist ".secrets\db_password.txt" (
  echo.
  echo   Supabase is not configured yet.
  echo.
  echo   1. Open  https://supabase.com/dashboard/project/gzfdkicrcnpfuvstvysd/settings/database
  echo   2. Connection string -^> *Session pooler* -^> copy the URI
  echo   3. Paste that single line into   backend\.secrets\db_url.txt
  echo   4. Run start.bat again  ^(it migrates, seeds and serves automatically^)
  echo.
  echo   Full walkthrough:  backend\.secrets\HOW_TO_CONNECT_SUPABASE.txt
  echo   Just want to look at the product now?  Run start-demo.bat
  echo.
  pause
  exit /b 1
)

echo [db] checking the Supabase connection
".venv\Scripts\python.exe" -m scripts.check_db || goto :error

echo [db] applying schema and demo data
".venv\Scripts\python.exe" -m scripts.migrate || goto :error
".venv\Scripts\python.exe" -m scripts.seed || goto :error
".venv\Scripts\python.exe" -m scripts.seed_phase2 || goto :error

echo.
echo [run] WZDM LiveRecord on http://localhost:8000
echo       sign in as rohit@wzdm.health / LiveRecord!2026
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
exit /b 0

:error
echo.
echo [error] The database step failed. The message above says which part.
echo         Full walkthrough: backend\.secrets\HOW_TO_CONNECT_SUPABASE.txt
pause
exit /b 1

