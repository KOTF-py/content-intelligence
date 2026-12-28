@echo off
setlocal
title Content Intelligence - Reset owner password
echo Content Intelligence by Scabera
echo Keep the workspace running. Press Ctrl+C to cancel.
echo.
python "%~dp0..\start.py" --recover-owner
set "result=%errorlevel%"
echo.
if "%result%"=="0" echo Return to Content Intelligence and sign in with your new password.
pause
exit /b %result%
