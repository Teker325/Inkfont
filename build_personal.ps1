#requires -Version 5.1
<#
  Builds the PERSONAL Inkfont edition: public portable app + personal handwriting
  samples (Zahar, Nikita4, Dima, Nikita2-SVG) bundled into _internal\samples\.

  The personal fonts live in samples\personal and samples\broken (excluded via .gitignore)
  and must never be uploaded to public GitHub Releases.

  Output:
    release-personal\Inkfont\Inkfont.exe
    dist\Inkfont-personal-1.0.1-win64.zip
#>
param(
    [switch]$RebuildPublic,
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Project

$Version = "1.0.1"
$DistRoot = Join-Path $Project "dist"
$PublicDir = Join-Path $DistRoot "Inkfont"
$ReleaseRoot = Join-Path $Project "release-personal"
$PersonalDir = Join-Path $ReleaseRoot "Inkfont"
$SamplesSrc = Join-Path $Project "samples"

if ($RebuildPublic -or -not (Test-Path (Join-Path $PublicDir "Inkfont.exe"))) {
    Write-Host "== Сначала собираю базовую публичную сборку ==" -ForegroundColor Cyan
    & (Join-Path $Project "build_exe.ps1") -SkipRuntime -NoZip
    if ($LASTEXITCODE -ne 0) { throw "Сборка базовой версии завершилась ошибкой" }
}

if (-not (Test-Path (Join-Path $SamplesSrc "personal"))) {
    throw "Папка samples\personal не найдена — нет личных шрифтов для сборки."
}

Write-Host "`n== Сборка личной версии Inkfont (Personal Edition) ==" -ForegroundColor Cyan
if (Test-Path $ReleaseRoot) { Remove-Item $ReleaseRoot -Recurse -Force }
New-Item -ItemType Directory -Path $ReleaseRoot -Force | Out-Null

& robocopy $PublicDir $PersonalDir /E /NFL /NDL /NJH /NJS /R:2 /W:2 | Out-Null
if ($LASTEXITCODE -gt 7) { throw "robocopy завершился с ошибкой: $LASTEXITCODE" }

$TargetSamples = Join-Path (Join-Path $PersonalDir "_internal") "samples"
New-Item -ItemType Directory -Path $TargetSamples -Force | Out-Null

$copiedCount = 0
foreach ($sub in @("personal", "broken")) {
    $srcSub = Join-Path $SamplesSrc $sub
    if (Test-Path $srcSub) {
        $dstSub = Join-Path $TargetSamples $sub
        New-Item -ItemType Directory -Path $dstSub -Force | Out-Null
        Get-ChildItem $srcSub -Filter "*.svg" | ForEach-Object {
            Copy-Item $_.FullName (Join-Path $dstSub $_.Name) -Force
            $copiedCount++
        }
    }
}
Write-Host "   добавлено личных образцов: $copiedCount" -ForegroundColor Green

$PersonalDataSrc = Join-Path $SamplesSrc "personal\data"
if (Test-Path $PersonalDataSrc) {
    $TargetData = Join-Path $PersonalDir "data"
    if (Test-Path $TargetData) { Remove-Item $TargetData -Recurse -Force }
    New-Item -ItemType Directory -Path $TargetData -Force | Out-Null
    & robocopy $PersonalDataSrc $TargetData /E /NFL /NDL /NJH /NJS /R:2 /W:2 | Out-Null
    if ($LASTEXITCODE -gt 7) { throw "robocopy data завершился с ошибкой: $LASTEXITCODE" }
    $fontCount = (Get-ChildItem (Join-Path $TargetData "fonts") -Directory -ErrorAction SilentlyContinue).Count
    Write-Host "   добавлено личных данных (data\fonts): $fontCount шрифтов" -ForegroundColor Green
}

$readme = @"
Inkfont $Version - portable (Personal Edition)

ВНИМАНИЕ: Личная сборка с персональными образцами почерка (Zahar, Nikita 4, Dima).
Не предназначена для публичного распространения и загрузки в GitHub Releases.

1. Запустите Inkfont.exe (двойной клик).
2. Все данные (шрифты, прописи, сканы) сохраняются в папке data рядом с exe.
3. Интернет не нужен: Python и зависимости уже внутри runtime\.
"@
[IO.File]::WriteAllText((Join-Path $PersonalDir "PORTABLE.txt"), $readme, (New-Object Text.UTF8Encoding($false)))
[IO.File]::WriteAllText((Join-Path $PersonalDir ".edition"), "personal`n", (New-Object Text.UTF8Encoding($false)))

if (-not $NoZip) {
    New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
    $zip = Join-Path $DistRoot "Inkfont-personal-$Version-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    $tarCmd = Get-Command tar.exe -ErrorAction SilentlyContinue
    if ($tarCmd) {
        Push-Location $ReleaseRoot
        try {
            & tar.exe -a -c -f $zip "Inkfont"
            if ($LASTEXITCODE -ne 0) { throw "tar.exe не смог упаковать личный архив" }
        } finally {
            Pop-Location
        }
    } else {
        Compress-Archive -Path $PersonalDir -DestinationPath $zip -CompressionLevel Optimal
    }
    $zipSize = (Get-Item $zip).Length
    Write-Host ("   dist\Inkfont-personal-$Version-win64.zip ({0:N0} МБ)" -f ($zipSize / 1MB)) -ForegroundColor Green
}

Write-Host "`nЛичная сборка готова." -ForegroundColor Green
Write-Host "  exe: $PersonalDir\Inkfont.exe"
if (-not $NoZip) {
    Write-Host "  zip: $(Join-Path $DistRoot "Inkfont-personal-$Version-win64.zip")"
}
exit 0
