# Builds the portable folder on top of the official python.org embeddable package.
# Every executable and DLL shipped is the one signed by the Python Software Foundation.
param(
    [string]$OutputDir = "dist_portable",
    [switch]$Zip
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$pythonVersion = "3.12.10"
$expectedSha256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
$url = "https://www.python.org/ftp/python/$pythonVersion/python-$pythonVersion-embed-amd64.zip"

$repo = Split-Path -Parent $PSScriptRoot
$out = if ([IO.Path]::IsPathRooted($OutputDir)) { $OutputDir } else { Join-Path $repo $OutputDir }
$root = Join-Path $out "Driftweb Optimizer"
$app = Join-Path $root "app"
$runtime = Join-Path $root "runtime"
$download = Join-Path ([IO.Path]::GetTempPath()) "python-$pythonVersion-embed-amd64.zip"

Invoke-WebRequest -Uri $url -OutFile $download -UseBasicParsing
$actual = (Get-FileHash $download -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expectedSha256) {
    throw "SHA-256 inesperado no pacote Python: $actual"
}

if (Test-Path $root) { Remove-Item $root -Recurse -Force }
New-Item -ItemType Directory -Force $runtime, $app | Out-Null
Expand-Archive -Path $download -DestinationPath $runtime -Force

# The interpreter and the DLLs it loads at startup stay in the root; the rest goes in runtime\.
foreach ($name in "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll") {
    Move-Item (Join-Path $runtime $name) $root
}
$exe = Join-Path $root "Driftweb Optimizer.exe"
Move-Item (Join-Path $runtime "pythonw.exe") $exe
Remove-Item (Join-Path $runtime "python.exe"), (Join-Path $runtime "python312._pth")

Set-Content -Path (Join-Path $root "python312._pth") -Encoding ascii -Value @(
    "runtime\python312.zip",
    "runtime",
    "app",
    "import site"
)

Copy-Item (Join-Path $repo "optimizer") $app -Recurse
Get-ChildItem $app -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
New-Item -ItemType Directory -Force (Join-Path $app "assets") | Out-Null
Copy-Item (Join-Path $repo "assets\driftweb-optimizer.ico"), (Join-Path $repo "assets\driftweb-optimizer.png") (Join-Path $app "assets")
Copy-Item (Join-Path $repo "Driftweb Optimizer.pyw"), (Join-Path $repo "scripts\sitecustomize.py"), (Join-Path $repo "LICENSE") $app
Set-Content -Path (Join-Path $app "packaged.marker") -Encoding ascii -Value "portable"

$signature = Get-AuthenticodeSignature $exe
if ($signature.Status -ne "Valid") {
    throw "Assinatura do executavel invalida: $($signature.Status)"
}

if ($Zip) {
    $dist = Join-Path $repo "dist"
    New-Item -ItemType Directory -Force $dist | Out-Null
    Compress-Archive -Path $root -DestinationPath (Join-Path $dist "Driftweb-Optimizer-Portable.zip") -CompressionLevel Optimal -Force
}

Write-Host "Pacote gerado em: $root"
