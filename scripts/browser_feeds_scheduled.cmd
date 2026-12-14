@echo off
rem One scheduled browser-feed session, started by Windows Task Scheduler
rem (anooj, 2026-12-10: unattended runs from 2026-12-11, local machine only).
rem
rem   browser_feeds_scheduled.cmd <platform> <run|capture> <python.exe>
rem
rem The guard decides exactly as it does by hand: a slot outside the daily cap,
rem the min gap, quiet hours or a pause is refused and opens no browser. A
rem challenge or an error pauses the platform until a person resumes it.
rem Output is appended to %USERPROFILE%\.mib-feeds\logs\<platform>.log, in
rem UTF-8, so an emoji in a post never stops a session on the console's code page.
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set LOGDIR=%USERPROFILE%\.mib-feeds\logs
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
cd /d "%~dp0.."
echo ===== %DATE% %TIME% %1 %2 >> "%LOGDIR%\%1.log"
"%~3" scripts\browser_feeds.py %2 %1 >> "%LOGDIR%\%1.log" 2>&1
echo ===== exit %ERRORLEVEL% >> "%LOGDIR%\%1.log"
endlocal
