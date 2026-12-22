#requires -Version 5.1
<#
  Builds the PUBLIC portable Inkfont edition (no personal handwriting samples).

  Output:
    dist\Inkfont\Inkfont.exe      native window, no console (public Czizh Pen 2 + Hershey Sans + RibbonDemo)
    dist\Inkfont\runtime\         embeddable Python + scan/font dependencies
    dist\Inkfont-1.0.1-win64.zip  public archive ready for GitHub Releases

  To build the personal edition (with Nikita4 / Zahar / Dima), run .\build_personal.ps1 afterwards.
#>
param(
    [switch]$SkipRuntime,
    [switch]$NoZip,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
$Workspace = Split-Path -Parent $Project
$BuildRoot = Join-Path $Project "build"
$Runtime = Join-Path $BuildRoot "runtime"
$Cache = Join-Path $BuildRoot "cache"
$PyWork = Join-Path $BuildRoot "pyinstaller"
$DistRoot = Join-Path $Project "dist"
$Dist = Join-Path $DistRoot "Inkfont"
$Version = "1.0.1"
$RuntimeZip = Join-Path $Cache "python-3.12.10-embed-amd64.zip"
$RuntimeUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"

function Write-Step($text) { Write-Host "`n== $text ==" -ForegroundColor Cyan }
function Write-Ok($text) { Write-Host "   $text" -ForegroundColor Green }
function Test-SafePath($p) {
    if (-not $p) { return $false }
    if ($p -match "WindowsApps\\python") { return $false }
    try { return (Test-Path -LiteralPath $p -ErrorAction Stop) } catch { return $false }
}

function Test-HasPip($pyExe) {
    if (-not (Test-SafePath $pyExe)) { return $false }
    try {
        & $pyExe -m pip --version *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

if (-not $Python) {
    $fullCandidates = @(
        $env:INKFONT_PYTHON,
        (Join-Path $Project ".venv\Scripts\python.exe"),
        (Join-Path $Workspace ".venv\Scripts\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:ProgramFiles "Python312\python.exe"),
        (Join-Path $env:USERPROFILE ".dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe")
    ) | Where-Object { Test-SafePath $_ }
    $Python = $fullCandidates | Where-Object { Test-HasPip $_ } | Select-Object -First 1
    if (-not $Python) {
        $Python = $fullCandidates | Select-Object -First 1
    }
    if (-not $Python -and (Test-SafePath (Join-Path $Runtime "python.exe")) -and (Test-Path (Join-Path $Project "build\buildlibs\PyInstaller"))) {
        $Python = (Join-Path $Runtime "python.exe")
    }
}
if (-not $Python) { throw "Python 3.12 с модулем pip не найден. Установите Python 3.12 или укажите -Python <path>." }

$Libs = Join-Path $Workspace ".pylibs"
$BuildLibs = Join-Path $BuildRoot "buildlibs"
$env:PYTHONPATH = "$Project"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

if (-not (Test-Path (Join-Path $BuildLibs "PyInstaller"))) {
    if (-not (Test-HasPip $Python)) {
        throw "Выбранный Python ($Python) не содержит pip (embeddable runtime). Укажите полноценный Python 3.12 через -Python <path>."
    }
    Write-Step "Build environment"
    New-Item -ItemType Directory -Path $BuildLibs -Force | Out-Null
    & $Python -m pip install --disable-pip-version-check --no-warn-script-location `
        --target $BuildLibs pyinstaller==6.22.3 pywebview==6.2.1 pythonnet==3.0.5 clr-loader==0.2.7.post0
    if ($LASTEXITCODE -ne 0) { throw "не удалось установить buildlibs" }
    Write-Ok "buildlibs готов"
}

Write-Host "Inkfont PUBLIC build" -ForegroundColor White
Write-Host "  python: $Python"
Write-Host "  libs:   $Libs"

# ------------------------------------------------------------------ version & icon
Write-Step "Ресурсы и иконка"
$verFile = Join-Path $Project "assets\version_info.txt"
if (-not (Test-Path $verFile)) {
    $verText = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=(1, 0, 1, 0), prodvers=(1, 0, 1, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable(u'040904B0', [
      StringStruct(u'CompanyName', u'Inkfont'),
      StringStruct(u'FileDescription', u'Inkfont - studio for single-line fonts'),
      StringStruct(u'FileVersion', u'$Version.0'),
      StringStruct(u'InternalName', u'Inkfont'),
      StringStruct(u'OriginalFilename', u'Inkfont.exe'),
      StringStruct(u'ProductName', u'Inkfont'),
      StringStruct(u'ProductVersion', u'$Version.0')])]),
    VarFileInfo([VarStruct(u'Translation', [1033, 1200])])
  ]
)
"@
    [IO.File]::WriteAllText($verFile, $verText, (New-Object Text.UTF8Encoding($false)))
}

$icon = Join-Path $Project "assets\app.ico"
if (-not (Test-Path $icon)) {
    $env:PYTHONPATH = "$Libs;$Project"
    & $Python (Join-Path $Project "tools\make_icon.py")
    $env:PYTHONPATH = "$Project"
    if ($LASTEXITCODE -ne 0) { throw "не удалось создать иконку" }
}
Write-Ok "assets\app.ico & assets\version_info.txt"

if ($SkipRuntime -and -not (Test-Path (Join-Path $Runtime "python.exe"))) {
    throw "runtime не найден, а указан -SkipRuntime"
}

# ------------------------------------------------------------------ runtime
if (-not $SkipRuntime) {
    Write-Step "Python runtime"
    if (-not (Test-Path (Join-Path $Runtime "python.exe"))) {
        New-Item -ItemType Directory -Path $Cache -Force | Out-Null
        if (-not (Test-Path $RuntimeZip)) {
            Write-Host "   скачиваю $RuntimeUrl"
            Invoke-WebRequest -Uri $RuntimeUrl -OutFile $RuntimeZip -UseBasicParsing
        }
        if (Test-Path $Runtime) { Remove-Item $Runtime -Recurse -Force }
        New-Item -ItemType Directory -Path $Runtime -Force | Out-Null
        Expand-Archive -LiteralPath $RuntimeZip -DestinationPath $Runtime -Force

        $pth = Get-ChildItem $Runtime -Filter "python*._pth" | Select-Object -First 1
        if (-not $pth) { throw "в embeddable runtime нет ._pth" }
        $lines = @("python312.zip", ".", "Lib\site-packages", "import site")
        [IO.File]::WriteAllLines($pth.FullName, $lines, (New-Object Text.UTF8Encoding($false)))
        New-Item -ItemType Directory -Path (Join-Path $Runtime "Lib\site-packages") -Force | Out-Null
        Write-Ok "runtime распакован"
    }

    $site = Join-Path $Runtime "Lib\site-packages"
    $probeCode = "import importlib.util as u; mods=['fontTools','pymupdf','numpy','PIL','lxml','pyphen']; print(','.join(m for m in mods if u.find_spec(m) is None))"
    $probe = & (Join-Path $Runtime "python.exe") -c $probeCode 2>$null
    if ($probe) {
        if (-not (Test-HasPip $Python)) {
            throw "Выбранный Python ($Python) не содержит pip для доустановки ($probe). Укажите полноценный Python 3.12 через -Python <path>."
        }
        Write-Host "   устанавливаю: $probe"
        & $Python -m pip install --disable-pip-version-check --no-warn-script-location `
            --target $site fonttools "pymupdf==1.24.14" numpy pillow lxml pyphen
        if ($LASTEXITCODE -ne 0) { throw "pip install для runtime не удался" }
    }
    & (Join-Path $Runtime "python.exe") -c "import fontTools,pymupdf,numpy,PIL,lxml,pyphen; print('runtime ok', fontTools.version)" 2>&1 | ForEach-Object { Write-Ok $_ }
    if ($LASTEXITCODE -ne 0) { throw "runtime не импортирует зависимости" }
}

# ------------------------------------------------------------------ PyInstaller
Write-Step "PyInstaller (Public)"
if (Test-Path $Dist) { Remove-Item $Dist -Recurse -Force }
if (Test-Path $PyWork) { Remove-Item $PyWork -Recurse -Force }
New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
$env:PYTHONPATH = "$BuildLibs;$Project"
Push-Location $Project
try {
    $pyiBoot = "import sys; sys.path[:0] = [r'$BuildLibs', r'$Project']; from PyInstaller.__main__ import run; run()"
    & $Python -c $pyiBoot (Join-Path $Project "Inkfont.spec") --noconfirm --clean `
        --distpath $DistRoot --workpath $PyWork
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился ошибкой" }
} finally {
    Pop-Location
    $env:PYTHONPATH = "$Project"
}
if (-not (Test-Path (Join-Path $Dist "Inkfont.exe"))) { throw "Inkfont.exe не собран" }
Write-Ok "dist\Inkfont\Inkfont.exe"

# ------------------------------------------------------------------ payload
Write-Step "Portable payload (Public — без личных образцов)"
if (Test-Path $Runtime) {
    if (Test-Path (Join-Path $Dist "runtime")) { Remove-Item (Join-Path $Dist "runtime") -Recurse -Force }
    Copy-Item $Runtime (Join-Path $Dist "runtime") -Recurse -Force
    Write-Ok "runtime скопирован"
}

# Guarantee no personal samples exist in the public bundle
$internalSamples = Join-Path (Join-Path $Dist "_internal") "samples"
if (Test-Path $internalSamples) {
    Remove-Item $internalSamples -Recurse -Force
}

foreach ($doc in @("README.ru.md", "README.md", "AI.md", "THIRD_PARTY.md")) {
    Copy-Item (Join-Path $Project $doc) (Join-Path $Dist $doc) -Force
}
Copy-Item (Join-Path $Project "Inkfont.exe.config") (Join-Path $Dist "Inkfont.exe.config") -Force
$readme = @"
Inkfont $Version - portable (Public Edition)

1. Запустите Inkfont.exe (двойной клик).
2. Все данные (шрифты, прописи, сканы) сохраняются в папке data рядом с exe.
3. Интернет не нужен: Python и зависимости уже внутри runtime\.
4. В публичную сборку включены только свободные образцы (Czizh Pen 2, Hershey Sans 1-stroke и RibbonDemo).

Если окно не открылось, рядом появится inkfont-error.log.
"@
[IO.File]::WriteAllText((Join-Path $Dist "PORTABLE.txt"), $readme, (New-Object Text.UTF8Encoding($false)))

$size = (Get-ChildItem $Dist -Recurse -File | Measure-Object Length -Sum).Sum
Write-Ok ("размер публичной сборки: {0:N0} МБ" -f ($size / 1MB))

# ------------------------------------------------------------------ zip
if (-not $NoZip) {
    Write-Step "Public ZIP"
    $zip = Join-Path $DistRoot "Inkfont-$Version-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    $tarCmd = Get-Command tar.exe -ErrorAction SilentlyContinue
    if ($tarCmd) {
        Push-Location $DistRoot
        try {
            & tar.exe -a -c -f $zip "Inkfont"
            if ($LASTEXITCODE -ne 0) { throw "tar.exe не смог упаковать архив" }
        } finally {
            Pop-Location
        }
    } else {
        Compress-Archive -Path $Dist -DestinationPath $zip -CompressionLevel Optimal
    }
    $zipSize = (Get-Item $zip).Length
    Write-Ok ("dist\Inkfont-$Version-win64.zip ({0:N0} МБ)" -f ($zipSize / 1MB))
}

Write-Host "`nПубличная сборка готова." -ForegroundColor Green
Write-Host "  exe: $Dist\Inkfont.exe"
if (-not $NoZip) {
    Write-Host "  zip: $(Join-Path $DistRoot "Inkfont-$Version-win64.zip")"
}
exit 0
