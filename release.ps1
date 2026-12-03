# Neue Voxa-Version veroeffentlichen:
#   1. APP_VERSION in diktat.py hochzaehlen (z. B. "1.2" -> "1.3")
#   2. .\release.ps1 "Was neu ist"
# Baut beide Installer, laedt den Code auf GitHub und erstellt ein Release. Die Voxa deiner Freunde
# findet es innerhalb von 6 Stunden und spielt es selbst ein (nur die App-Datei, kein Modell).
# Neue Bibliotheken braucht ein Update? Dann muessen Freunde einmal den neuen Installer starten.
param([string]$Notes = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$gh = "$env:LOCALAPPDATA\Programs\gh\bin\gh.exe"
Push-Location $root
try {
    $version = (Select-String -Path diktat.py -Pattern '^APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
    & $gh release view "v$version" *> $null
    if ($LASTEXITCODE -eq 0) { throw "v$version gibt es schon - zaehl APP_VERSION in diktat.py hoch." }

    & "$root\installer\build_installer.ps1"
    $tmp = Join-Path $env:TEMP "voxa-release"
    New-Item -ItemType Directory -Force $tmp | Out-Null
    Copy-Item diktat.py "$tmp\voxa.pyw" -Force

    git add -A
    git commit -m "Voxa $version" | Out-Null
    git push

    if (-not $Notes) { $Notes = "Voxa $version" }
    & $gh release create "v$version" VoxaSetup.exe VoxaSetup-Lite.exe "$tmp\voxa.pyw" --title "Voxa $version" --notes $Notes
    Write-Host "Fertig: Voxa $version ist veroeffentlicht."
}
finally { Pop-Location }
