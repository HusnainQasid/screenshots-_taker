@echo off
setlocal
cd /d "%~dp0"

if exist "C:\Users\ail32\AppData\Local\Python\bin\pythonw.exe" (
    start "" "C:\Users\ail32\AppData\Local\Python\bin\pythonw.exe" "%~dp0main.py"
    exit /b 0
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0main.py"
    exit /b 0
)

python "%~dp0main.py"
