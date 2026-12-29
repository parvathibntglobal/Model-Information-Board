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
set RC=%ERRORLEVEL%
echo ===== exit %RC% >> "%LOGDIR%\%1.log"
rem Exit with the session's own code, so Task Scheduler shows a refusal (2) or
rem an error as a failed run. Ending on the echo above reported 0x0 for two
rem days of refused runs (2026-12-12 to 12-14, a stale browser lock).
rem The session's own code was itself 0 for every run and capture until
rem 2026-12-23 (scripts/browser_feeds.py, session_exit_code): since then 0 is a
rem session that ended ok, 1 one that ended anything else, 2 no session. 4 is no
rem session because the machine had no internet (2026-12-29); nothing is paused.
endlocal & exit /b %RC%
