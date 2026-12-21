# Inkfont launcher.
# Finds a real Python 3.10+ (skipping the Windows Store stub) and starts the desktop window.

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$Workspace = Split-Path -Parent $PSScriptRoot

function Test-RealPython($p) {
    if (-not $p) { return $false }
    if ($p -match "WindowsApps\\python") { return $false }
    try { return (Test-Path -LiteralPath $p -ErrorAction Stop) } catch { return $false }
}

$candidates = @(
    $env:INKFONT_PYTHON,
    (Join-Path $PSScriptRoot ".venv\Scripts\python.exe"),
    (Join-Path $Workspace ".venv\Scripts\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
    (Join-Path $env:ProgramFiles "Python312\python.exe"),
    (Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"),
    (Join-Path $PSScriptRoot "build\runtime\python.exe"),
    (Join-Path $PSScriptRoot "dist\Inkfont\runtime\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
    (Join-Path $env:ProgramFiles "Python311\python.exe")
) | Where-Object { Test-RealPython $_ }

$python = $candidates | Select-Object -First 1
if (-not $python) {
    $cmdSource = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (Test-RealPython $cmdSource) {
        $python = $cmdSource
    }
}
if (-not $python) {
    Write-Host "Python 3.10+ не найден." -ForegroundColor Red
    Write-Host "Установите Python и зависимости: pip install -r requirements.txt"
    Read-Host "Enter — выйти"
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"
Write-Host "Inkfont: $python" -ForegroundColor DarkGray
& $python "app.py" @args
