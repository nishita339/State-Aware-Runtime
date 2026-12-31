@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3 run_study.py --full --workers 2
goto done
:usepython
python run_study.py --full --workers 2
:done
if errorlevel 1 echo Study did not finish. Read the first error above. Python 3.12 is recommended.
pause
