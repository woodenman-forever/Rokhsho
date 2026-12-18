@echo off
setlocal
cd /d "%~dp0"
set "PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -c "import sys; assert sys.version_info >= (3,11)" || goto fail
set "PYTHONPATH=%CD%\.packages"
if exist ".packages\ready" goto run
"%PY%" -m pip install --upgrade --target ".packages" -r requirements.txt || goto fail
echo installed> ".packages\ready"
:run
"%PY%" -B app.py
if errorlevel 1 goto fail
exit /b
:fail
echo Check Python 3.12, pip, internet or port 5050.
pause
