# Installs the setup file silently, opens a book in the installed app with a clean PATH, then uninstalls.
$ErrorActionPreference = "Stop"
$env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
$setup = (Get-ChildItem dist/*-setup.exe)[0].FullName
Start-Process $setup "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait
$app = "$env:LOCALAPPDATA\Programs\ArcLibra"
if (!(Test-Path "$app\ArcLibra.exe")) { throw "not installed" }
"{0:N0} MB installed" -f ((Get-ChildItem $app -Recurse | Measure-Object Length -Sum).Sum / 1MB)
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem, System.Drawing, System.Windows.Forms
$book = "$env:TEMP\Sách thử.epub"
Remove-Item $book -ErrorAction Ignore
$zip = [IO.Compression.ZipFile]::Open($book, "Create")
function Add($name, $text) { $w = New-Object IO.StreamWriter($zip.CreateEntry($name).Open()); $w.Write($text); $w.Dispose() }
Add "META-INF/container.xml" '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="a.opf"/></rootfiles></container>'
Add "a.opf" '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Test book</dc:title></metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>'
Add "a.xhtml" ('<html><body><h1>Installed app works</h1>' + ('<p>' + 'Xin chao cac ban doc sach. ' * 40 + '</p>') * 30 + '</body></html>')
$zip.Dispose()
$env:ARCLIBRA_BENCH = "1"
$log = "$env:LOCALAPPDATA\arclibra\log.txt"
foreach ($run in 1..3) {
  $p = Start-Process "$app\ArcLibra.exe" "`"$book`"" -PassThru
  foreach ($i in 1..60) { Start-Sleep -Milliseconds 500; if ((Test-Path $log) -and (Select-String -Quiet "first page laid out" $log)) { break } }
  Start-Sleep 2
  if ($run -eq 3) {
    New-Item -ItemType Directory -Force shots | Out-Null
    $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object Drawing.Bitmap $b.Width, $b.Height
    [Drawing.Graphics]::FromImage($bmp).CopyFromScreen(0, 0, 0, 0, $bmp.Size)
    $bmp.Save("$PWD\shots\installed.png")
  }
  $text = if (Test-Path $log) { Get-Content $log -Raw } else { "no log" }
  $text
  if ($p.HasExited) { throw "the app closed by itself" }
  $p.CloseMainWindow() | Out-Null
  if (!$p.WaitForExit(8000)) { "had to stop it"; $p.Kill() }
  if ($text -notmatch "first page laid out") { throw "book did not open" }
  Remove-Item $log
}
Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES" -Wait
Start-Sleep 2
if (Test-Path "$app\ArcLibra.exe") { throw "not uninstalled" }
