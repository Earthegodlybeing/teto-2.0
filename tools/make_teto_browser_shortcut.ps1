# make_teto_browser_shortcut.ps1
# Creates a Desktop shortcut "Opera GX (Teto browser)": a SECOND Opera that has its own profile
# (no logins, no history of yours) and a debugging port that only this PC can reach. Teto reads
# and clicks web pages through that port. Your everyday Opera is not touched; both can run at once.
#
# Why a separate profile: since Chrome 136 a debugging port only works with its own profile
# folder, and anything that can reach the port can control the browser, including its logins.
# So log in inside the Teto browser only to the sites you want Teto to work on.
#
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File tools\make_teto_browser_shortcut.ps1
$ErrorActionPreference = "Stop"
$port = 9222   # keep in sync with BROWSER_PORT in config.py

$roots = @("$env:LOCALAPPDATA\Programs", $env:ProgramFiles, ${env:ProgramFiles(x86)})
$exe = $null
foreach ($root in $roots) {
    foreach ($name in @("Opera GX", "Opera")) {
        $candidate = Join-Path $root "$name\opera.exe"
        if (Test-Path $candidate) { $exe = $candidate; break }
    }
    if ($exe) { break }
}
if (-not $exe) {
    Write-Host "Could not find opera.exe in the usual places."
    Write-Host "Find it with: Get-ChildItem `"$env:LOCALAPPDATA\Programs`" -Recurse -Filter opera.exe"
    exit 1
}

$profile = Join-Path $env:LOCALAPPDATA "Teto2\opera-profile"
New-Item -ItemType Directory -Force -Path $profile | Out-Null

$desktop = [Environment]::GetFolderPath("Desktop")
$link = Join-Path $desktop "Opera GX (Teto browser).lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.Arguments = "--user-data-dir=`"$profile`" --remote-debugging-port=$port --remote-debugging-address=127.0.0.1 --no-first-run --no-default-browser-check"
$shortcut.WorkingDirectory = Split-Path $exe
$shortcut.IconLocation = "$exe,0"
$shortcut.Description = "Teto's own Opera: separate profile, debugging port $port on this PC only"
$shortcut.Save()

Write-Host "Found Opera:  $exe"
Write-Host "Profile:      $profile   (not in the project folder, never committed)"
Write-Host "Created:      $link"
Write-Host ""
Write-Host "Start it from that shortcut. You can keep your normal Opera open next to it."
Write-Host "Then check it:  python cdp.py     (should print the browser version and its tabs)"
