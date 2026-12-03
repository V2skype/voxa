# Baut VoxaSetup.exe (grosses Modell, 3,1 GB) und VoxaSetup-Lite.exe (Turbo-Modell, 1,6 GB)
# mit dem in Windows eingebauten C#-Compiler. Die Versionsnummer steht nur in diktat.py.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
Copy-Item (Join-Path $root "diktat.py") (Join-Path $here "voxa.pyw") -Force
Copy-Item (Join-Path $here "icon.ico") (Join-Path $here "voxa.ico") -Force
Push-Location $here
foreach ($v in @(@{ out = "VoxaSetup.exe"; def = "" }, @{ out = "VoxaSetup-Lite.exe"; def = "/define:LITE" })) {
    & $csc /nologo /target:winexe /optimize+ $v.def /out:"$root\$($v.out)" /win32icon:voxa.ico `
        /resource:voxa.pyw,voxa.pyw /resource:voxa.ico,voxa.ico `
        /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
        VoxaSetup.cs
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Kompilieren fehlgeschlagen: $($v.out)" }
}
Remove-Item voxa.pyw, voxa.ico
Pop-Location
