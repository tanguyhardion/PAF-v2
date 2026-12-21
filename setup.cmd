@echo off
rem Sets up AI & Data Watch after a fresh clone, then starts it. Safe to run again: it skips what is
rem already done and never overwrites .env, config.yaml or the database. Needs Python 3.11+.
setlocal
cd /d "%~dp0"
set "VENV_PY=.venv\Scripts\python.exe"

echo.
echo [1/6] Checking Python...
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
  echo       Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/
  echo       and tick "Add python.exe to PATH", then run this again.
  goto :fail
)
python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>&1
if errorlevel 1 echo       Note: requirements.lock targets Python 3.13; with another version the install may fall back.
for /f "delims=" %%v in ('python --version') do echo       %%v found.

echo [2/6] Virtual environment...
if exist "%VENV_PY%" (
  echo       .venv already exists, kept.
) else (
  python -m venv .venv
  if errorlevel 1 goto :fail
  echo       Created .venv.
)

echo [3/6] Installing dependencies, this can take a few minutes...
"%VENV_PY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
"%VENV_PY%" -m pip install -r requirements.lock --quiet --disable-pip-version-check
if errorlevel 1 (
  echo       The pinned versions in requirements.lock did not install; trying requirements.txt instead.
  "%VENV_PY%" -m pip install -r requirements.txt --quiet --disable-pip-version-check
  if errorlevel 1 goto :fail
)
echo       Done.

echo [4/6] Settings file .env...
if exist .env (
  echo       .env already exists, kept.
) else (
  copy .env.example .env >nul
  echo       Copied .env.example to .env.
)
"%VENV_PY%" -m aidwatch.session_secret
if errorlevel 1 goto :fail

echo [5/6] AI provider...
"%VENV_PY%" -m aidwatch.setup_check

echo [6/6] Starting the app at http://localhost:8000  (Ctrl+C to stop)
if not exist aidwatch.db echo       No database yet: the app starts empty until the first run, or copy an aidwatch.db here.
echo.
"%VENV_PY%" -m uvicorn aidwatch.main:app --host 127.0.0.1 --port 8000
goto :eof

:fail
echo.
echo Setup stopped. Fix the problem above and run setup.cmd again.
pause
exit /b 1
