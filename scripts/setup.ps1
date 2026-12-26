# Instala las dependencias del servidor y de la interfaz. Requiere Python 3.12 o posterior, Node 22 o posterior y Git.
. "$PSScriptRoot\entorno.ps1"
if (-not (Test-Path $Python)) { py -3.12 -m venv "$Raiz\backend\.venv"; Test-Exit 'Crear el entorno de Python' }
Push-Location "$Raiz\backend"
try { & $Python -m pip install -e '.[dev]'; Test-Exit 'Instalar el servidor' } finally { Pop-Location }
Push-Location "$Raiz\frontend"
try { npm ci; Test-Exit 'Instalar la interfaz' } finally { Pop-Location }
& "$PSScriptRoot\build.ps1"
