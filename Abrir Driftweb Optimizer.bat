@echo off
setlocal
cd /d "%~dp0"

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "Driftweb Optimizer.pyw"
    exit /b 0
)

where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw -3 "Driftweb Optimizer.pyw"
    exit /b 0
)

where python >nul 2>&1
if %errorlevel%==0 (
    start "" python "Driftweb Optimizer.pyw"
    exit /b 0
)

echo Python 3 nao encontrado no PATH.
pause
exit /b 1
