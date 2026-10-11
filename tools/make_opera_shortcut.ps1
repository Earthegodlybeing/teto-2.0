# make_opera_shortcut.ps1
# Creates a Desktop shortcut "Opera GX (Teto)" that starts Opera with
# --force-renderer-accessibility, so Windows UI Automation can see web page content
# (buttons, links, search boxes). Your existing Opera shortcuts are not touched.
#
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File tools\make_opera_shortcut.ps1
$ErrorActionPreference = "Stop"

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

$desktop = [Environment]::GetFolderPath("Desktop")
$link = Join-Path $desktop "Opera GX (Teto).lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.Arguments = "--force-renderer-accessibility"
$shortcut.WorkingDirectory = Split-Path $exe
$shortcut.IconLocation = "$exe,0"
$shortcut.Description = "Opera with page accessibility on, so Teto can see page content"
$shortcut.Save()

Write-Host "Found Opera: $exe"
Write-Host "Created: $link"
Write-Host "Close Opera completely (also the tray icon), then start it from this shortcut."
