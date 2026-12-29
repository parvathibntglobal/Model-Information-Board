@echo off
rem One scheduled YouTube browser job, started by Windows Task Scheduler
rem (anooj, 2026-12-16: YouTube moves from runs by hand to tasks, like the
rem browser feeds; scripts/register_browser_tasks.ps1 registers it).
rem
rem   youtube_scheduled.cmd <job> <lane python.exe> <home scroll steps>
rem
rem The team's own scheduler (src/internal_api.py) stays OFF: starting it
rem registers all 28 of its jobs. This runs ONE job through port/run_job.py,
rem exactly as the hand run in the README does, and the shared browser's rules
rem decide it as they decide a hand run: paused, switched off, quiet hours, the
rem daily cap or the gap refuse before Chrome opens. Refused only by time (the
rem last three) is exit 0; paused or switched off waits on a person, exit 2; no
rem internet is exit 4 and no job runs (2026-12-29).
rem
rem Before the job, the local Postgres the lane reads and writes (port 5433,
rem scripts/dev-postgres.ps1, which starts it only when it is down). It does
rem not survive a reboot, and on 2026-12-16 a run spent 30 minutes retrying
rem it. If it cannot be started, or never accepts a connection, the job does not
rem run (exit 3).
rem
rem Output is appended to %USERPROFILE%\.mib-feeds\logs\youtube.log, in UTF-8.
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set API_AUTH_DISABLED=true
set HOME_RECS_SCROLL_STEPS=%~3
set LOGDIR=%USERPROFILE%\.mib-feeds\logs
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
cd /d "%~dp0.."
echo ===== %DATE% %TIME% youtube %1 (scroll steps %~3) >> "%LOGDIR%\youtube.log"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\..\scripts\dev-postgres.ps1" >> "%LOGDIR%\youtube.log" 2>&1
if errorlevel 1 (
  echo local Postgres did not start: the job did not run >> "%LOGDIR%\youtube.log"
  echo ===== exit 3 >> "%LOGDIR%\youtube.log"
  endlocal & exit /b 3
)
"%~2" port\run_job.py %1 >> "%LOGDIR%\youtube.log" 2>&1
set RC=%ERRORLEVEL%
echo ===== exit %RC% >> "%LOGDIR%\youtube.log"
rem Exit with the job's own code (port/run_job.py: 0 clean or "not now", 1
rem failed, 2 refused until a person acts), so Task Scheduler shows anything
rem but 0 as a failure.
endlocal & exit /b %RC%
