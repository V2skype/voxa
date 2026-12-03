# Publish a new Voxa version:
#   1. bump APP_VERSION in diktat.py (e.g. "1.3" -> "1.4")
#   2. .\release.ps1 "What's new"
# Builds the installer, pushes the code to GitHub and creates a release. Everyone's Voxa finds it
# within 6 hours and installs it by itself (only the app file, never the model).
# If an update needs new libraries, people have to run the new installer once.
param([string]$Notes = "")
# Windows PowerShell treats git/gh notes on stderr as errors, so we check exit codes ourselves
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$gh = "$env:LOCALAPPDATA\Programs\gh\bin\gh.exe"
function Test-Ok($what) { if ($LASTEXITCODE -ne 0) { Pop-Location; throw "$what failed" } }

Push-Location $root
$version = (Select-String -Path diktat.py -Pattern '^APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
& $gh release view "v$version" *> $null
if ($LASTEXITCODE -eq 0) { Pop-Location; throw "v$version already exists - bump APP_VERSION in diktat.py." }

& "$root\installer\build_installer.ps1"
$tmp = Join-Path $env:TEMP "voxa-release"
New-Item -ItemType Directory -Force $tmp | Out-Null
Copy-Item diktat.py "$tmp\voxa.pyw" -Force

git add -A 2>$null
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { git commit -q -m "Voxa $version" 2>$null; Test-Ok "git commit" }
git push -q 2>$null
Test-Ok "git push"

if (-not $Notes) { $Notes = "Voxa $version" }
& $gh release create "v$version" VoxaSetup.exe "$tmp\voxa.pyw" --title "Voxa $version" --notes $Notes
Test-Ok "Creating the release"
Pop-Location
Write-Host "Done: Voxa $version is published."
