#requires -Version 5.1
<#
.SYNOPSIS
  Register every browser task on this machine from one table: the browser
  feeds and YouTube, under \MIB\ in Windows Task Scheduler.
.DESCRIPTION
  Until 2026-12-16 the eight feed tasks were made by hand and YouTube ran only
  by hand. This script is now the one place their times and settings live
  (contract/browser_feeds.yaml points here). Run it again after changing the
  table; it replaces each task it names and touches no other.

  Without -Apply it prints what it would register and changes nothing.

  WHAT EACH TASK GETS, and where it came from (anooj 2026-12-16, "adopt
  everything we can" from the YouTube team's scheduler):

    a random start delay of up to $RandomDelayMinutes min   the team's 30 min splay
    wake the machine, catch up a slot missed while off     as the feed tasks had
    a second start of the same task is ignored             the team's max_instances=1
    a time limit: 1 h a feed, 2 h a YouTube job            the team's 2 h lock ceiling

  The time limit stops the whole process tree. The lock that run held then
  names a process that has ended, and the next run releases it
  (collect/browser_feeds/lock.py); two runs that meet wait for each other
  (lock_wait_seconds) instead of losing the slot.

  THE TIMES. Each platform's afternoon slot is 4 h 44 min after its morning
  one, so a morning run up to 44 min late (the random delay plus a wait for
  the lock) still leaves min_gap_minutes (240) before it. The evening slot
  only catches up: sessions_per_day caps a platform at 2. YouTube has one slot
  for each of its two jobs, its cap being 2 sessions a day in all
  (youtube_lane/config/browser_stops.yaml), 5 h apart.

  The tasks run as the signed-in user, only while signed in (Interactive): the
  browser is a visible window and the profiles are that user's.
.PARAMETER Python
  The board's Python for the feeds, e.g. C:\Users\me\Model-Information-Board\.venv\Scripts\python.exe
.PARAMETER LanePython
  The YouTube lane's Python, e.g. <checkout>\youtube_lane\.venv\Scripts\python.exe
.PARAMETER Apply
  Register the tasks. Each task it replaces is exported first, to
  %USERPROFILE%\.mib-feeds\backups\scheduled-tasks-<date>\.
.EXAMPLE
  .\scripts\register_browser_tasks.ps1 -Python C:\...\python.exe -LanePython C:\...\python.exe
  .\scripts\register_browser_tasks.ps1 -Python C:\...\python.exe -LanePython C:\...\python.exe -Apply
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$LanePython,
    [switch]$Apply
)
$ErrorActionPreference = "Stop"

$Checkout = Split-Path $PSScriptRoot -Parent
$TaskPath = "\MIB\"
$RandomDelayMinutes = 20

# name, the wrapper's arguments, the slots, the time limit in hours
$Feed = Join-Path $Checkout "scripts\browser_feeds_scheduled.cmd"
$Lane = Join-Path $Checkout "youtube_lane\port\youtube_scheduled.cmd"
$Tasks = @(
    @{ Name = "browser-feeds-x";         Wrapper = $Feed; Args = @("x", "run", $Python);                Times = @("09:01", "13:45", "19:05"); Hours = 1 }
    @{ Name = "browser-feeds-reddit";    Wrapper = $Feed; Args = @("reddit", "run", $Python);           Times = @("09:21", "14:05", "19:25"); Hours = 1 }
    @{ Name = "browser-feeds-substack";  Wrapper = $Feed; Args = @("substack", "run", $Python);         Times = @("09:41", "14:25", "19:45"); Hours = 1 }
    @{ Name = "browser-feeds-dailydev";  Wrapper = $Feed; Args = @("dailydev", "run", $Python);         Times = @("10:01", "14:45", "20:05"); Hours = 1 }
    @{ Name = "browser-feeds-github";    Wrapper = $Feed; Args = @("github", "run", $Python);           Times = @("10:21", "15:05", "20:25"); Hours = 1 }
    @{ Name = "browser-feeds-quora";     Wrapper = $Feed; Args = @("quora", "capture", $Python);        Times = @("10:41", "15:25", "20:45"); Hours = 1 }
    @{ Name = "browser-feeds-devto";     Wrapper = $Feed; Args = @("devto", "capture", $Python);        Times = @("11:01", "15:45", "21:05"); Hours = 1 }
    @{ Name = "browser-feeds-lesswrong"; Wrapper = $Feed; Args = @("lesswrong", "capture", $Python);    Times = @("11:21", "16:05", "21:25"); Hours = 1 }
    # YouTube: Home with one scroll, as the lane's README runs it by hand.
    @{ Name = "youtube-home";            Wrapper = $Lane; Args = @("home", $LanePython, "1");           Times = @("11:45");                   Hours = 2 }
    @{ Name = "youtube-subscriptions";   Wrapper = $Lane; Args = @("subscriptions", $LanePython, "1");  Times = @("16:45");                   Hours = 2 }
    # YouTube through RapidAPI, no browser (anooj 2026-12-17: the site's Videos
    # shelf publishes only RapidAPI-found videos, and nothing collected them on
    # a schedule). The third argument is unused by these jobs.
    #   keywords         the team's job: YT-API search for the primary keywords,
    #                    recent uploads only (KEYWORDS_UPLOAD_DATE), then selection
    #   srt_backfill     the team's caption job (3 videos a run; they ran it every
    #                    10 min): after keywords, after Home, after Subscriptions
    #   channel_history  WEEKLY, not daily: it samples up to 100 past videos per
    #                    channel once and then skips that channel, so it is a
    #                    backfill for channels added since, not a feed of new uploads
    @{ Name = "youtube-keywords";        Wrapper = $Lane; Args = @("keywords", $LanePython, "1");       Times = @("09:30");                   Hours = 1 }
    @{ Name = "youtube-captions";        Wrapper = $Lane; Args = @("srt_backfill", $LanePython, "1");   Times = @("10:30", "13:30", "18:30", "21:30"); Hours = 1 }
    @{ Name = "youtube-channel-history"; Wrapper = $Lane; Args = @("channel_history", $LanePython, "1"); Times = @("08:30");                  Hours = 2; Weekly = "Sunday" }
)

foreach ($p in @($Python, $LanePython, $Feed, $Lane)) {
    if (-not (Test-Path $p)) { throw "not found: $p" }
}

function Format-CmdArgs([string]$Wrapper, [string[]]$A) {
    # cmd /c ""<wrapper>" a b "c"": the outer quotes are cmd's own
    $quoted = ($A | ForEach-Object { if ($_ -match '[\s\\]') { '"' + $_ + '"' } else { $_ } }) -join " "
    return '/c ""' + $Wrapper + '" ' + $quoted + '"'
}

$backup = Join-Path $env:USERPROFILE (".mib-feeds\backups\scheduled-tasks-" + (Get-Date -Format "yyyy-MM-dd-HHmm"))
$user = "$env:USERDOMAIN\$env:USERNAME"

foreach ($t in $Tasks) {
    $arguments = Format-CmdArgs $t.Wrapper $t.Args
    $when = ($t.Times -join " ") + $(if ($t.Weekly) { " " + $t.Weekly + "s" } else { "" })
    $line = "{0,-26} {1,-20} delay<= {2} min  limit {3} h  cmd.exe {4}" -f `
        $t.Name, $when, $RandomDelayMinutes, $t.Hours, $arguments
    if (-not $Apply) { Write-Host "would register  $line"; continue }

    $existing = Get-ScheduledTask -TaskPath $TaskPath -TaskName $t.Name -ErrorAction SilentlyContinue
    if ($existing) {
        New-Item -ItemType Directory -Force -Path $backup | Out-Null
        Export-ScheduledTask -TaskPath $TaskPath -TaskName $t.Name |
            Out-File -Encoding unicode (Join-Path $backup ($t.Name + ".xml"))
    }
    $triggers = foreach ($at in $t.Times) {
        $tr = if ($t.Weekly) { New-ScheduledTaskTrigger -Weekly -DaysOfWeek $t.Weekly -At $at }
              else { New-ScheduledTaskTrigger -Daily -At $at }
        $tr.RandomDelay = "PT{0}M" -f $RandomDelayMinutes
        $tr
    }
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $arguments -WorkingDirectory $Checkout
    $settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours $t.Hours) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
    Register-ScheduledTask -TaskPath $TaskPath -TaskName $t.Name -Action $action `
        -Trigger $triggers -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "registered     $line"
}
if ($Apply -and (Test-Path $backup)) { Write-Host "the tasks replaced were exported to $backup" }
if (-not $Apply) { Write-Host "nothing changed; add -Apply to register" }
