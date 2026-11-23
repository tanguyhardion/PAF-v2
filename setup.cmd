@echo off
rem Sets up AI & Data Watch after a fresh clone, then starts it. Safe to run again: it skips what is
rem already done and never overwrites .env, config.yaml or the database. Needs Python 3.11+ and Node.
setlocal
cd /d "%~dp0"
set "VENV_PY=.venv\Scripts\python.exe"

echo.
echo [1/6] Checking Python and Node...
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
  echo       Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/
  echo       and tick "Add python.exe to PATH", then run this again.
  goto :fail
)
python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 13) else 1)" >nul 2>&1
if errorlevel 1 echo       Note: requirements.lock targets Python 3.13; with another version the install may fall back.
node --version >nul 2>&1
if errorlevel 1 (
  echo       Node is needed to generate the session secret. Install it from https://nodejs.org/
  goto :fail
)
for /f "delims=" %%v in ('python --version') do echo       %%v, Node found.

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
node -e "const fs=require('fs'),s='SESSION_SECRET='+require('crypto').randomBytes(48).toString('base64url');let t=fs.readFileSync('.env','utf8');const m=t.match(/^SESSION_SECRET=([^\r\n]*)/m);if(m&&!['','change-me'].includes(m[1].trim())){console.log('      SESSION_SECRET already set, kept.');process.exit(0)}t=m?t.replace(m[0],s):t.replace(/\s*$/,'\n'+s+'\n');fs.writeFileSync('.env',t);console.log('      New random SESSION_SECRET written to .env.')"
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
