# Builds VoxaSetup.exe (the person picks the speech model while installing)
# with the C# compiler that ships with Windows. The version number lives only in diktat.py.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
Copy-Item (Join-Path $root "diktat.py") (Join-Path $here "voxa.pyw") -Force
Copy-Item (Join-Path $here "icon.ico") (Join-Path $here "voxa.ico") -Force
Push-Location $here
& $csc /nologo /target:winexe /optimize+ /out:"$root\VoxaSetup.exe" /win32icon:voxa.ico `
        /resource:voxa.pyw,voxa.pyw /resource:voxa.ico,voxa.ico `
        /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
        VoxaSetup.cs
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "Compiling VoxaSetup.exe failed" }
Remove-Item voxa.pyw, voxa.ico
Pop-Location
