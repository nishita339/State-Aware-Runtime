@echo off
setlocal
cd /d "%~dp0"
set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 goto ready
set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 goto missing
:ready
%PY% --version
%PY% my_first_check.py
if errorlevel 1 goto failed
%PY% first_run.py
if errorlevel 1 goto failed
echo Success. Opening the local dashboard.
start "" "%~dp0VeriSense-Lab.html"
goto end
:failed
echo Run stopped. Read the first error above. Make sure the ZIP was fully extracted.
goto end
:missing
echo No compatible Python found. Install Python 3.12 with the launcher to run the code.
echo Opening saved results only. No new experiments were run.
if exist "%~dp0VeriSense-Lab.html" start "" "%~dp0VeriSense-Lab.html"
:end
pause
endlocal
