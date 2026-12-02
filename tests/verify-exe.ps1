$ErrorActionPreference = 'Stop'
$StudyRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $StudyRoot
$StudyExecutable = (Resolve-Path -LiteralPath (Join-Path $StudyRoot 'dist\LearnGraph.exe')).Path
$StudyPython = (Resolve-Path -LiteralPath (Join-Path $StudyRoot '.venv\Scripts\python.exe')).Path
$StudyScratch = Join-Path $StudyRoot ("work\패키지검증-" + [guid]::NewGuid().ToString('N'))
$StudyPreviousData = $env:LEARNGRAPH_DATA_DIR

function Invoke-StudySmoke {
    $StudyRun = Start-Process -FilePath $StudyExecutable -WorkingDirectory $StudyScratch -ArgumentList '--verify-startup' -PassThru
    try {
        if (-not $StudyRun.WaitForExit(45000)) { throw 'Packaged startup did not finish within 45 seconds.' }
        if ($StudyRun.ExitCode -ne 0) { throw "Packaged startup failed with exit code $($StudyRun.ExitCode)." }
    } finally {
        if (-not $StudyRun.HasExited) {
            $StudyRun.Kill($true)
            $StudyRun.WaitForExit()
        }
    }
    $StudySnapshot = Get-Content -Raw -LiteralPath (Join-Path $StudyScratch 'exe-startup.json') | ConvertFrom-Json
    if ($StudySnapshot.dashboard -ne 'dashboard' -or $StudySnapshot.quick_check[0].quick_check -ne 'ok' -or
        $StudySnapshot.database -ne (Join-Path $StudyScratch 'learngraph.sqlite3')) {
        throw 'The packaged dashboard or SQLite path check failed.'
    }
    return $StudySnapshot
}

try {
    New-Item -ItemType Directory -Path $StudyScratch -Force | Out-Null
    $env:LEARNGRAPH_DATA_DIR = $StudyScratch
    $StudyFirst = Invoke-StudySmoke
    if ($StudyFirst.task_titles.Count -ne 0 -or $StudyFirst.series_count -ne 0) { throw 'The isolated database was not empty.' }
    Write-Output 'PASS: the EXE opened its dashboard from a different working directory and initialized SQLite.'
    & $StudyPython tests/verify_exe_data.py
    if ($LASTEXITCODE -ne 0) { throw 'Could not prepare test data.' }
    $StudySecond = Invoke-StudySmoke
    if ($StudySecond.task_titles.Count -ne 3 -or $StudySecond.series_count -ne 1 -or
        @($StudySecond.task_titles | Where-Object { $_ -ne 'Persisted task' }).Count -ne 0) {
        throw 'The EXE did not read the persisted task and repetition records after restart.'
    }
    Write-Output 'PASS: the EXE reopened the Unicode data directory and read the persisted task and recurrence.'
} finally {
    $env:LEARNGRAPH_DATA_DIR = $StudyPreviousData
}
