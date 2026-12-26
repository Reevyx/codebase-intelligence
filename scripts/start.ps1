# Arranca la aplicacion en este equipo. Ctrl+C o cerrar la ventana la detiene. -IA usa el modelo local de Ollama.
param([int]$Port = 8765, [switch]$NoBrowser, [switch]$IA, [string]$Modelo = 'qwen3.5:4b')
. "$PSScriptRoot\entorno.ps1"
$Url = "http://127.0.0.1:$Port"
function Test-Url([string]$Direccion) { try { Invoke-RestMethod $Direccion -TimeoutSec 3 } catch { $null } }
$Activa = Test-Url "$Url/api/health"
if ($Activa -and $Activa.status -eq 'ok') {
    Write-Host "Ya estaba abierta: $Url"
    if ($IA) { Write-Host 'Para cambiar de modo, cierra antes la otra ventana.' }
    if (-not $NoBrowser) { Start-Process $Url }
    return
}
if (-not (Test-Path $Python)) { throw 'Falta instalar: ejecuta scripts\setup.ps1' }
if (-not (Test-Path "$Raiz\frontend\dist\index.html")) { & "$PSScriptRoot\build.ps1" }
if ($IA) {
    $env:CODEINTEL_AI_PROVIDER = 'ollama'
    $env:CODEINTEL_AI_MODEL = $Modelo
    if (-not (Test-Url 'http://127.0.0.1:11434/api/version')) {
        Write-Host 'Ollama no esta abierto. Abrelo desde el menu Inicio antes de pulsar "Sintetizar con IA"; lo demas ya funciona.'
    }
}
if (-not $NoBrowser) { Start-Job { param($u) for ($i = 0; $i -lt 120; $i++) { try { Invoke-WebRequest "$u/api/health" -UseBasicParsing | Out-Null; Start-Process $u; break } catch { Start-Sleep -Milliseconds 500 } } } -ArgumentList $Url | Out-Null }
Write-Host "Codebase Intelligence: $Url"
Write-Host 'Deja esta ventana abierta mientras la uses. Para terminar, cierrala.'
Push-Location "$Raiz\backend"
try { & $Python -m codeintel --port $Port } finally { Pop-Location }
