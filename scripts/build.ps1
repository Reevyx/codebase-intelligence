# Comprueba tipos y compila la interfaz en frontend\dist, desde donde la sirve el servidor.
. "$PSScriptRoot\entorno.ps1"
Push-Location "$Raiz\frontend"
try { npm run typecheck; Test-Exit 'Comprobar tipos'; npm run build; Test-Exit 'Compilar' } finally { Pop-Location }
