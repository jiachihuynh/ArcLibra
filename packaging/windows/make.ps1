# One command from source to installer. See BUILD-WINDOWS.md.
#   powershell -ExecutionPolicy Bypass -File packaging\windows\make.ps1
param([string]$Msys2 = "C:\msys64", [switch]$SkipPackages)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")
$bash = "$Msys2\usr\bin\bash.exe"
if (!(Test-Path $bash)) { throw "MSYS2 not found in $Msys2. Install it: winget install MSYS2.MSYS2" }
$iscc = @("${env:ProgramFiles(x86)}", $env:ProgramFiles, "$env:LOCALAPPDATA\Programs") |
  ForEach-Object { "$_\Inno Setup 6\ISCC.exe" } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (!$iscc) { throw "Inno Setup 6 not found. Install it: winget install JRSoftware.InnoSetup" }

$env:MSYSTEM = "UCRT64"
$env:CHERE_INVOKING = "1"
$env:PYTHONUTF8 = "1"
function Msys($command) {
  & $bash -lc $command
  if ($LASTEXITCODE) { throw "failed: $command" }
}
if (!$SkipPackages) {
  & $bash -lc "pacman -Syu --noconfirm"      # may end the shell when it updates itself, hence the second run
  Msys "pacman -Syu --noconfirm"
  $packages = "gcc gtk3 python-gobject python-cairo python-lxml poppler poppler-data librsvg adwaita-icon-theme pyinstaller"
  Msys ("pacman -S --needed --noconfirm " + (($packages -split " " | ForEach-Object { "mingw-w64-ucrt-x86_64-$_" }) -join " "))
}
Msys "packaging/windows/build.sh native"
Msys "python -m unittest discover -s tests"
Msys "packaging/windows/build.sh"

$version = (Select-String -Path arclibra\__init__.py -Pattern '__version__ = "(.*)"').Matches[0].Groups[1].Value
$webview = "build\MicrosoftEdgeWebview2Setup.exe"
if (!(Test-Path $webview)) { Invoke-WebRequest -UseBasicParsing "https://go.microsoft.com/fwlink/p/?LinkId=2124703" -OutFile $webview }
if ((Get-AuthenticodeSignature $webview).Status -ne "Valid") { throw "bad signature on $webview" }
& $iscc /Q "/DVersion=$version" packaging\windows\arclibra.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }
Compress-Archive -Force dist\ArcLibra "dist\ArcLibra-$version-windows-x64-portable.zip"
Get-ChildItem dist | Format-Table Name, Length
