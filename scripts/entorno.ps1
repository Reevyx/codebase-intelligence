# Todo lo que se descarga o genera queda junto al proyecto, no en C:
$ErrorActionPreference = 'Stop'
$Raiz = Split-Path $PSScriptRoot -Parent
$env:PIP_CACHE_DIR = "$Raiz\.cache\pip"
$env:npm_config_cache = "$Raiz\.cache\npm"
$env:TMP = $env:TEMP = "$Raiz\.cache\tmp"
New-Item -ItemType Directory -Force $env:PIP_CACHE_DIR, $env:npm_config_cache, $env:TMP | Out-Null
$Python = "$Raiz\backend\.venv\Scripts\python.exe"
function Test-Exit([string]$Paso) { if ($LASTEXITCODE -ne 0) { throw "$Paso termino con codigo $LASTEXITCODE" } }
