#requires -Version 5.1
#
# THE FLOOR IS 5.1 AND IT IS ENFORCED HERE RATHER THAN DESCRIBED IN A DOC.
# A version error naming the requirement beats a syntax error partway through
# a download, and a reader who never opens docs/dev-database.md still gets it.
#
# 5.1 is genuinely enough, verified by reading rather than by impression: no
# `&&`, `||`, `??`, `?.`, no ternary, no `-AsHashtable`, no `-Parallel`, no
# `$PSStyle`, `Get-Error` or `Join-String`. And the script was already WRITTEN
# for 5.1 - the two comments below reason explicitly about 5.1's native-stderr
# ErrorRecord wrapping and its UTF-8 BOM, which are 5.1 problems that 7 does
# not have. The `.EXAMPLE` block used to say `pwsh`, so the only thing
# claiming 7 was this file's own help, contradicting its own body.

<#
.SYNOPSIS
  Bring up a disposable local Postgres for the write-path tests.

.DESCRIPTION
  `tests/test_registry_load_db.py` covers the registry write path, and it
  cannot run without a database. Six real defects survived a green suite
  because those tests skipped for want of one, so this exists to make the
  database boring to obtain rather than a per-session chore.

  Everything lives under %LOCALAPPDATA%\modelboard-pg, outside the repo and
  outside any session-scoped temp directory. Nothing here is committed.

  MEASURED 2026-08-18 on one machine, after several test runs:
      pg\      1,562 files    130.5 MB   the extracted binaries
      pgdata\ 24,487 files    898.8 MB   the data directory
      total   26,051 files  1,029.6 MB
  The binaries are the small half. `pgdata` is what actually fills a disk, and
  it grows with every run because the suite creates and drops schemas rather
  than vacuuming. Budget a gigabyte, not a hundred megabytes.

  THIS DATABASE IS DESTROYED BY THE TEST SUITE. The `conn` fixture runs
  DROP SCHEMA public CASCADE on every test. The script marks the instance as
  disposable in a `modelboard_meta` schema that survives that drop, and the
  fixture refuses to run against any database lacking the mark. See
  docs/dev-database.md.

.PARAMETER Stop
  Stop the server and exit.

.PARAMETER Destroy
  Stop the server and delete the data directory. Binaries are kept.

.EXAMPLE
  .\scripts\dev-postgres.ps1
  .\scripts\dev-postgres.ps1 -Stop

  Runs under Windows PowerShell 5.1 or PowerShell 7. Invoked by path rather
  than through `pwsh`, which named a binary the script never needed.
#>
[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$Destroy
)

$ErrorActionPreference = "Stop"

$PG_VERSION = "17.6-1"
$PORT       = 5433
$DBNAME     = "modelboard_test"
$USER       = "postgres"
$READY_SECONDS = 900   # how long a start may take to accept connections (Wait-ServerReady)

$root    = Join-Path $env:LOCALAPPDATA "modelboard-pg"
$binRoot = Join-Path $root "pg"
$bin     = Join-Path $binRoot "pgsql\bin"
$data    = Join-Path $root "pgdata"
$log     = Join-Path $root "pg.log"
$zip     = Join-Path $root "pg.zip"

$repo   = Split-Path $PSScriptRoot -Parent
$envTest = Join-Path $repo ".env.test"

# THE CLUSTER'S OWN PORT, NOT THE DEFAULT, once it has one. Another program can
# hold 5433 on a machine (2026-12-23: a different project's Docker Postgres), and
# the cluster then runs on another port pinned in its postgresql.conf. With the
# fixed 5433, `Test-ServerRunning` (which asks by data folder) said "running" and
# psql/createdb below went to 5433, the OTHER program's server.
$conf = Join-Path $data "postgresql.conf"
if (Test-Path $conf) {
    $pinned = Select-String -Path $conf -Pattern '^\s*port\s*=\s*(\d+)' | Select-Object -First 1
    if ($pinned) { $PORT = [int]$pinned.Matches[0].Groups[1].Value }
}

$DSN = "postgresql://$USER@localhost:$PORT/$DBNAME"

# Refuses when $PORT is held by anything but this cluster's own postgres.exe, so
# no psql, createdb or mark below ever reaches another program's server.
function Assert-PortIsOurs {
    $held = Get-NetTCPConnection -LocalPort $PORT -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $held) { return }
    $ours = Join-Path $bin "postgres.exe"
    $path = (Get-CimInstance Win32_Process -Filter "ProcessId=$($held.OwningProcess)").ExecutablePath
    if ($path -ne $ours) {
        throw ("port $PORT is held by another program (pid $($held.OwningProcess)), not this " +
            "cluster. Nothing was done. Pin a free port in $conf (port = NNNN) and run this again.")
    }
}

New-Item -ItemType Directory -Force -Path $root | Out-Null


# Every pg_ctl call's output, appended with the call and its exit code.
$pgCtlLog = Join-Path $root "pg_ctl.log"
# Where each call writes first, one file a call (see Invoke-PgCtl).
$pgCtlCalls = Join-Path $root "pg_ctl-calls"

function Invoke-PgCtl {
    param([string[]]$PgArgs)
    # Returns pg_ctl's exit code; its output is appended to $pgCtlLog.
    #
    # THE SERVER INHERITS WHATEVER PG_CTL HOLDS, FOR AS LONG AS IT RUNS.
    # `pg_ctl start` leaves postgres running with every inheritable handle
    # pg_ctl was given, so pg_ctl must be given nothing of ours. Measured
    # 2026-12-21 on a throwaway cluster (port 5434), under 5.1 with "Stop" as
    # below, three ways of starting it that each broke something:
    #
    #   & pg_ctl.exe @PgArgs > $null 2>&1      (the call until 2026-12-21)
    #     clean data directory   started the server, then never returned:
    #                            5.1 reads a redirected native command through
    #                            a pipe, `> $null` included, and postgres held it
    #     stale postmaster.pid   died on pg_ctl's stderr warning "another server
    #                            might be running; trying to start server
    #                            anyway", wrapped by 5.1 in an ErrorRecord that
    #                            "Stop" made terminating, before pg_ctl started
    #                            anything. An unclean shutdown leaves this, and
    #                            it is why the scheduled YouTube jobs found no
    #                            database: 13 runs in a row, 2026-12-17 21:41 to
    #                            2026-12-20 22:40 IST, each logged that warning
    #                            and exited 3.
    #
    #   Start-Process -NoNewWindow -RedirectStandardOutput/-Error <files>
    #     returned, and the server started; but Start-Process then starts
    #     pg_ctl with handle inheritance on, so the server also held THIS
    #     script's own output. Run as the scheduled wrappers run it
    #     (cmd /c "... >> youtube.log 2>&1"), every later run failed at once,
    #     exit 1: "The process cannot access the file because it is being used
    #     by another process" (the log the server held). Run with its output
    #     captured through a pipe, the caller waited until the server stopped.
    #
    # So: Start-Process with neither -NoNewWindow nor a redirect, which goes
    # through ShellExecute and passes pg_ctl no handle at all, runs
    # cmd /d /c with the redirect to a file of this call's own. The server
    # then holds only that file (its start call's), which the next call
    # leaves in place. We wait for cmd alone, never its descendants
    # (Start-Process -Wait would wait for the server), and cmd /c exits with
    # pg_ctl's code. pg_ctl's output is evidence, not our verdict: the caller
    # judges by what it can check (Test-ServerRunning).
    New-Item -ItemType Directory -Force -Path $pgCtlCalls | Out-Null
    # earlier calls' files; one a running server still holds stays, silently
    Get-ChildItem -Path $pgCtlCalls -Filter "*.txt" |
        Remove-Item -Force -ErrorAction SilentlyContinue
    $callOut = Join-Path $pgCtlCalls ("{0}-{1}.txt" -f (Get-Date -Format "yyyyMMdd-HHmmss-fff"), $PID)
    # 5.1 joins -ArgumentList with bare spaces, so each argument is quoted
    # here; none of ours contains a double quote.
    $argLine = ($PgArgs | ForEach-Object { '"' + $_ + '"' }) -join " "
    $cmdLine = '/d /c ""{0}" {1} > "{2}" 2>&1"' -f (Join-Path $bin "pg_ctl.exe"), $argLine, $callOut
    $p = Start-Process -FilePath "cmd.exe" -ArgumentList $cmdLine -WindowStyle Hidden -PassThru
    $null = $p.Handle   # 5.1: without a cached handle, ExitCode reads as null
    $p.WaitForExit()
    $rc = $p.ExitCode
    $head = "== {0}  pg_ctl {1}  exit {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $argLine, $rc
    $body = if (Test-Path $callOut) { @(Get-Content -Path $callOut) } else { @("(no output file)") }
    Add-Content -Path $pgCtlLog -Encoding utf8 -Value (@($head) + $body)
    return $rc
}

function Test-ServerRunning {
    if (-not (Test-Path $data)) { return $false }
    # `status` starts nothing, so capturing it is safe. The exit code is the
    # answer, and a stderr line from it must not end the script under 5.1.
    $ErrorActionPreference = "Continue"
    & (Join-Path $bin "pg_ctl.exe") -D $data status *> $null
    return ($LASTEXITCODE -eq 0)
}

# RUNNING IS NOT READY (2026-12-29). After an unclean stop the server first syncs
# its whole data directory and refuses every connection meanwhile ("the database
# system is starting up"). pg_ctl waits 60 s by default, then this script went on
# and the YouTube job started against a database that refused it: keywords on 27
# and 28 Dec, and captions, exited 1 that way. On those three starts of 28 Dec it
# took 129 to 168 s; the slowest start in this machine's pg.log took 639 s, so the
# limit is above that. Returns only when a connection is accepted, else throws.
function Wait-ServerReady {
    $ErrorActionPreference = "Continue"
    $until = (Get-Date).AddSeconds($READY_SECONDS)
    $said = $false
    while ($true) {
        & (Join-Path $bin "pg_isready.exe") -h localhost -p $PORT -q *> $null
        if ($LASTEXITCODE -eq 0) { return }
        if (-not (Test-ServerRunning)) { throw "the server stopped while starting, see $log" }
        if ((Get-Date) -ge $until) {
            throw "the server is running but accepted no connection in $READY_SECONDS s, see $log"
        }
        if (-not $said) { Write-Host "waiting for the server to accept connections ..."; $said = $true }
        Start-Sleep -Seconds 2
    }
}


# ── stop / destroy ────────────────────────────────────────────────────────

if ($Stop -or $Destroy) {
    if (Test-ServerRunning) {
        $null = Invoke-PgCtl @("-D", $data, "-m", "fast", "stop")
        Write-Host "server stopped"
    } else {
        Write-Host "server was not running"
    }
    if ($Destroy) {
        Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
        Remove-Item -Force $envTest -ErrorAction SilentlyContinue
        Write-Host "data directory and .env.test removed"
    }
    exit 0
}


# ── binaries ──────────────────────────────────────────────────────────────

if (-not (Test-Path (Join-Path $bin "initdb.exe"))) {

    if (-not (Test-Path $zip)) {
        Write-Host "downloading PostgreSQL $PG_VERSION (about 315 MB, once) ..."
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 1800 `
            -Uri "https://get.enterprisedb.com/postgresql/postgresql-$PG_VERSION-windows-x64-binaries.zip" `
            -OutFile $zip
    }

    Write-Host "extracting server binaries ..."
    # Two traps here, both cost real time to diagnose:
    #
    #   1. `Expand-Archive -Force` fails partway through its own cleanup with
    #      "Cannot find path ... because it does not exist" on files it is in
    #      the middle of replacing. Do not use it.
    #
    #   2. The archive bundles pgAdmin 4, whose vendored Python packages nest
    #      deep enough to blow Windows MAX_PATH, and .NET ExtractToDirectory
    #      throws DirectoryNotFoundException on them. We need the server, not
    #      pgAdmin, so extract only pgsql/bin, pgsql/lib and pgsql/share.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $wanted  = @("pgsql/bin/", "pgsql/lib/", "pgsql/share/")
    $archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
    try {
        $taken = 0
        foreach ($entry in $archive.Entries) {
            if ($entry.FullName.EndsWith("/")) { continue }
            $keep = $false
            foreach ($prefix in $wanted) {
                if ($entry.FullName.StartsWith($prefix)) { $keep = $true; break }
            }
            if (-not $keep) { continue }

            $target = Join-Path $binRoot ($entry.FullName -replace "/", "\")
            $parent = Split-Path $target -Parent
            if (-not (Test-Path $parent)) {
                New-Item -ItemType Directory -Force -Path $parent | Out-Null
            }
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $true)
            $taken++
        }
        Write-Host "extracted $taken files"
    }
    finally { $archive.Dispose() }
}

if (-not (Test-Path (Join-Path $bin "initdb.exe"))) {
    throw "initdb.exe not found under $bin after extraction"
}


# ── cluster ───────────────────────────────────────────────────────────────

if (-not (Test-Path $data)) {
    Write-Host "initdb ..."
    # trust auth: this instance is disposable, listens on localhost only, and
    # holds nothing but test fixtures.
    & (Join-Path $bin "initdb.exe") -D $data -U $USER --auth=trust --encoding=UTF8 `
        > (Join-Path $root "initdb.log") 2>&1
    if ($LASTEXITCODE -ne 0) { throw "initdb failed, see $root\initdb.log" }
}

if (-not (Test-ServerRunning)) {
    Assert-PortIsOurs
    Write-Host "starting on port $PORT ..."
    $rc = Invoke-PgCtl @("-D", $data, "-l", $log, "-o", "-p $PORT", "-w", "-t", "$READY_SECONDS", "start")
    if (-not (Test-ServerRunning)) {
        throw "server did not start (pg_ctl exit $rc), see $log and $pgCtlLog"
    }
}
# Running by its data folder says nothing about the port: check who answers there.
Assert-PortIsOurs
# Also when this run did not start it: another job may have, moments ago.
Wait-ServerReady


# ── database and the disposable mark ──────────────────────────────────────

$psql = Join-Path $bin "psql.exe"

$exists = & $psql -h localhost -p $PORT -U $USER -tAc `
    "SELECT 1 FROM pg_database WHERE datname='$DBNAME'"
if (-not $exists) {
    & (Join-Path $bin "createdb.exe") -h localhost -p $PORT -U $USER $DBNAME
    Write-Host "created database $DBNAME"
}

# The mark lives in its own schema on purpose. The test fixture runs
# DROP SCHEMA public CASCADE, which would take the mark with it if it sat in
# public, and the second test run would then refuse to start.
#
# It records the DSN this script created. The fixture compares host, port and
# database name against the DSN it is connecting with, so copying the table
# into a real database to unblock yourself does not work either.
# client_min_messages: `CREATE ... IF NOT EXISTS` emits a NOTICE on stderr,
# and Windows PowerShell 5.1 wraps any native stderr line in an ErrorRecord,
# which $ErrorActionPreference = "Stop" then turns into a terminating error.
# The notice is noise; silence it rather than papering over stderr generally.
& $psql -h localhost -p $PORT -U $USER -d $DBNAME -q -v ON_ERROR_STOP=1 -c @"
SET client_min_messages = warning;
CREATE SCHEMA IF NOT EXISTS modelboard_meta;
CREATE TABLE IF NOT EXISTS modelboard_meta.disposable (
  dsn        text PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO modelboard_meta.disposable (dsn) VALUES ('$DSN')
  ON CONFLICT (dsn) DO NOTHING;
"@

# .env.test is gitignored via the `.env.*` rule. tests/conftest.py reads it
# when TEST_DATABASE_URL is not already set, so a new shell needs no setup.
#
# WriteAllText with an explicit no-BOM encoder, NOT `Set-Content -Encoding
# utf8`: Windows PowerShell 5.1 writes a UTF-8 BOM, and the reader would then
# see the first key as "<BOM>TEST_DATABASE_URL" and quietly not match it.
# The reader also tolerates a BOM, but two defences are cheap and this one
# stops the bad file being created at all.
[System.IO.File]::WriteAllText(
    $envTest, "TEST_DATABASE_URL=$DSN`n", (New-Object System.Text.UTF8Encoding($false)))

& $psql -h localhost -p $PORT -U $USER -tAc "SELECT version();"
Write-Host ""
Write-Host "TEST_DATABASE_URL=$DSN"
Write-Host "written to $envTest (gitignored)"
Write-Host ""
Write-Host "run:   .venv\Scripts\python.exe -m pytest tests -q"
Write-Host "stop:  .\scripts\dev-postgres.ps1 -Stop"
