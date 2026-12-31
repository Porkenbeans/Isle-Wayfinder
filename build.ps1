param(
    [switch]$Install,
    [switch]$RefreshSurvey,
    [switch]$OverlaySmoke
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
function RunPython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed (exit $LASTEXITCODE)" }
}

if (!(Test-Path -LiteralPath $python)) {
    & py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 is required to build.' }
    RunPython -m pip install --disable-pip-version-check -r requirements-build.txt
}
if ($RefreshSurvey) {
    RunPython tools\survey.py --refresh
} elseif (!(Test-Path 'assets\gateway.json') -or !(Test-Path 'assets\terrain.webp') -or
          !(Test-Path 'assets\rivers.webp') -or !(Test-Path 'assets\wayfinder.ico')) {
    RunPython tools\survey.py
}
RunPython -m unittest discover -s tests -v
if ($OverlaySmoke) { RunPython tests\overlay_smoke.py }

$name = 'Isle Wayfinder'
RunPython -m PyInstaller --noconfirm --onedir --windowed --noupx --log-level WARN `
    --name $name --icon assets\wayfinder.ico --add-data 'assets:assets' `
    --add-data 'README.md:.' --collect-submodules winrt --exclude-module numpy `
    --exclude-module cv2 --exclude-module tkinter --exclude-module PIL app.py
$package = Join-Path $PSScriptRoot "dist\$name"
$exe = Join-Path $package "$name.exe"
$test = Start-Process -FilePath $exe -ArgumentList '--self-test' -Wait -PassThru
$report = Join-Path $env:LOCALAPPDATA 'IsleWayfinder\self-test.json'
if (Test-Path $report) { Get-Content -LiteralPath $report -Encoding UTF8 }
if ($test.ExitCode -ne 0) { throw 'Packaged map or Windows OCR check failed.' }

if ($Install) {
    $destination = Join-Path $env:LOCALAPPDATA "Programs\$name"
    $target = Join-Path $destination "$name.exe"
    $alternate = Join-Path $destination 'alternate'
    $alternateTarget = Join-Path $alternate "$name.exe"
    $shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) "$name.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($shortcut)
    if ((Test-Path -LiteralPath $shortcut) -and $link.TargetPath -notin @($target, $alternateTarget)) {
        throw 'A different shortcut already uses this name.'
    }
    if ((Test-Path -LiteralPath $destination) -and !(Test-Path -LiteralPath "$destination\.wayfinder")) {
        throw 'This installation directory is already in use.'
    }
    $running = @(Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object { $_.Path })
    if ($target -in $running) {
        # Keep all files of the currently running game companion together and intact.
        if (($alternateTarget -in $running) -or ((Test-Path -LiteralPath $alternate) -and
                !(Test-Path -LiteralPath "$alternate\.wayfinder"))) {
            throw 'The alternate directory is busy. Exit Wayfinder before updating.'
        }
        $destination = $alternate
        $target = $alternateTarget
    }
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    New-Item -ItemType File -Path "$destination\.wayfinder" -Force | Out-Null
    Copy-Item -Path "$package\*" -Destination $destination -Recurse -Force
    $link.TargetPath = $target
    $link.WorkingDirectory = $destination
    $link.IconLocation = "$target,0"
    $link.Description = 'Gateway map and mini-map for The Isle: EVRIMA'
    $link.Save()
    Write-Host "Desktop launcher: $shortcut"
    Write-Host "Installed: $target"
    if ($running.Count) { Write-Host 'Exit Wayfinder in the tray, then relaunch it using the desktop shortcut.' }
} else {
    Write-Host "Built: $exe"
}
