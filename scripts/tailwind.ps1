# Compile le CSS sous Windows avec l'exécutable autonome de Tailwind 4 (sans Node.js).
# Usage : .\scripts\tailwind.ps1            (compilation minifiée)
#         .\scripts\tailwind.ps1 -Watch     (développement)
param([switch]$Watch)
$ErrorActionPreference = "Stop"
$Version = "v4.3.5"
$Bin = ".bin\tailwindcss-$Version.exe"
if (-not (Test-Path $Bin)) {
  New-Item -ItemType Directory -Force -Path .bin | Out-Null
  Invoke-WebRequest -Uri "https://github.com/tailwindlabs/tailwindcss/releases/download/$Version/tailwindcss-windows-x64.exe" -OutFile $Bin
}
if ($Watch) { & $Bin -i static/src/input.css -o static/css/app.css --watch }
else { & $Bin -i static/src/input.css -o static/css/app.css --minify }
