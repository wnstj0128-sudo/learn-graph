$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$StudyPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $StudyPython)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
}
& $StudyPython -m pip install -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Could not install build dependencies.' }
New-Item -ItemType Directory -Path build -Force | Out-Null
& $StudyPython -c 'from learngraph.app import configure_application; app=configure_application(); assert app.windowIcon().pixmap(80, 80).save("build/LearnGraph.ico")'
if ($LASTEXITCODE -ne 0) { throw 'Could not create the application icon.' }
$StudyQtRuntime = Join-Path $PSScriptRoot '.venv\Lib\site-packages\PySide6'
$StudyPreviousPath = $env:Path
$StudyPackArgs = @(
    '--noconfirm', '--windowed', '--onefile', '--name', 'LearnGraph', '--noupx',
    '--icon', 'build/LearnGraph.ico', '--add-data', 'schema.sql:.', '--add-data', 'assets:assets',
    '--collect-data', 'tzdata',
    '--add-binary', "$(Join-Path $StudyQtRuntime 'vcruntime140.dll'):.",
    '--add-binary', "$(Join-Path $StudyQtRuntime 'vcruntime140_1.dll'):.", 'main.py'
)
try {
    # DLL analysis must not capture a third-party copy of a Windows system library.
    $env:Path = "$(Split-Path -Parent $StudyPython);$env:SystemRoot\System32;$env:SystemRoot"
    & $StudyPython -m PyInstaller @StudyPackArgs
    if ($LASTEXITCODE -ne 0) { throw 'Could not package LearnGraph.' }
} finally {
    $env:Path = $StudyPreviousPath
}
