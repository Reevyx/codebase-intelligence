# Pruebas y comprobaciones. -Offline omite las que usan internet, -Perf anade el benchmark, -Rapido omite el navegador.
param([switch]$Offline, [switch]$Perf, [switch]$Rapido)
. "$PSScriptRoot\entorno.ps1"
Push-Location "$Raiz\backend"
try {
    & $Python -m ruff check codeintel tests; Test-Exit 'ruff'
    & $Python -m mypy; Test-Exit 'mypy'
    if ($Offline) { & $Python -m pytest -m 'not live and not perf' } else { & $Python -m pytest }
    Test-Exit 'Pruebas del servidor'
    if ($Perf) { & $Python -m pytest -m perf -s; Test-Exit 'Benchmark' }
} finally { Pop-Location }
Push-Location "$Raiz\frontend"
try {
    npm run typecheck; Test-Exit 'Tipos de la interfaz'
    npm test; Test-Exit 'Pruebas de la interfaz'
    if (-not $Rapido) { npm run build; Test-Exit 'Compilar'; npm run e2e; Test-Exit 'Pruebas en navegador' }
} finally { Pop-Location }
